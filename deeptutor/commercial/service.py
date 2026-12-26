from __future__ import annotations
import json
import math
import os
from contextlib import nullcontext
from datetime import UTC, datetime
from typing import Any
import httpx
from .db import CommercialDatabase, new_id, utcnow


class BillingError(RuntimeError): pass


class CommercialService:
    def __init__(self, db: CommercialDatabase): self.db=db

    def current_pricing(self, conn, model: str, feature: str, org_multiplier: float) -> dict[str, Any]:
        version=conn.execute("SELECT * FROM pricing_versions WHERE status='active' AND effective_at<=? ORDER BY effective_at DESC LIMIT 1",(utcnow(),)).fetchone()
        if not version: raise BillingError("没有生效的计费版本")
        model_row=conn.execute("SELECT * FROM model_prices WHERE pricing_version_id=? AND model=?",(version['id'],model)).fetchone()
        if not model_row: raise BillingError(f"模型 {model} 未配置价格")
        feature_row=conn.execute("SELECT * FROM feature_prices WHERE pricing_version_id=? AND code=?",(version['id'],feature)).fetchone()
        if not feature_row: raise BillingError(f"功能 {feature} 未配置价格")
        return {"version_id":version['id'],"version_name":version['name'],"points_per_yuan":version['points_per_yuan'],"global_multiplier":version['global_multiplier'],"global_minimum":version['minimum_points'],"input_price":model_row['input_yuan_per_million'],"output_price":model_row['output_yuan_per_million'],"fixed_yuan":model_row['fixed_yuan'],"model_multiplier":model_row['model_multiplier'],"feature_multiplier":feature_row['multiplier'],"fixed_points":feature_row['fixed_points'],"feature_minimum":feature_row['minimum_points'],"organization_multiplier":org_multiplier}

    @staticmethod
    def calculate(snapshot: dict[str,Any], input_tokens:int, output_tokens:int) -> tuple[float,int]:
        cost=(input_tokens/1_000_000*snapshot['input_price'] + output_tokens/1_000_000*snapshot['output_price'] + snapshot['fixed_yuan'])
        variable=math.ceil(cost*snapshot['points_per_yuan']*snapshot['global_multiplier']*snapshot['model_multiplier']*snapshot['feature_multiplier']*snapshot['organization_multiplier'])
        points=max(int(snapshot['global_minimum']),int(snapshot['feature_minimum']),variable+int(snapshot['fixed_points']))
        return round(cost,8), points

    def reserve(self, request_id:str, campus_id:str, staff_id:str, device_id:str, model:str, feature:str, estimated_input:int, max_output:int, *, student: bool = False) -> dict[str,Any]:
        with self.db.transaction() as conn:
            prior=conn.execute("SELECT * FROM ai_requests WHERE request_id=?",(request_id,)).fetchone()
            if prior: return {"duplicate":True, **dict(prior)}
            campus=conn.execute("SELECT c.*,o.price_multiplier,o.status org_status,w.id wallet_id,w.balance,w.frozen FROM campuses c JOIN organizations o ON o.id=c.organization_id JOIN wallets w ON w.organization_id=o.id WHERE c.id=?",(campus_id,)).fetchone()
            if not campus or campus['status']!='active' or campus['org_status']!='active': raise BillingError("机构或校区已停用")
            month=datetime.now(UTC).strftime('%Y-%m')
            if campus['budget_month'] != month:
                conn.execute("UPDATE campuses SET monthly_used=0,budget_month=? WHERE id=?",(month,campus_id)); monthly_used=0
            else: monthly_used=campus['monthly_used']
            snap=self.current_pricing(conn,model,feature,float(campus['price_multiplier']))
            _, reserve_points=self.calculate(snap,max(estimated_input,1),max(max_output,1))
            account_table = 'student_accounts' if student else 'staff_accounts'
            staff=conn.execute(f"SELECT daily_limit FROM {account_table} WHERE id=? AND campus_id=? AND status='active'",(staff_id,campus_id)).fetchone()
            if not staff: raise BillingError("账号不存在或已停用")
            if student:
                pending = conn.execute("""SELECT COALESCE(SUM(frozen_points),0) FROM ai_requests
                    WHERE campus_id=? AND status='pending'""", (campus_id,)).fetchone()[0]
                monthly_used += pending
            if staff['daily_limit']:
                day=datetime.now(UTC).strftime('%Y-%m-%d')+'%'
                used=conn.execute("SELECT COALESCE(SUM(actual_points),0) used FROM ai_requests WHERE staff_id=? AND status='success' AND created_at LIKE ?",(staff_id,day)).fetchone()['used']
                if student:
                    used += conn.execute("""SELECT COALESCE(SUM(frozen_points),0) FROM ai_requests
                        WHERE staff_id=? AND status='pending' AND created_at LIKE ?""", (staff_id, day)).fetchone()[0]
                if used+reserve_points>staff['daily_limit']: raise BillingError("已超过每日点数上限")
            available=int(campus['balance'])-int(campus['frozen'])
            if available < reserve_points: raise BillingError(f"余额不足，需要预留 {reserve_points} 点，可用 {available} 点")
            if campus['monthly_budget'] and monthly_used+reserve_points>campus['monthly_budget']: raise BillingError("已超过校区月度预算")
            rid=new_id('aireq')
            conn.execute("UPDATE wallets SET frozen=frozen+?,updated_at=? WHERE id=?",(reserve_points,utcnow(),campus['wallet_id']))
            conn.execute("INSERT INTO ai_requests VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",(rid,request_id,campus['organization_id'],campus_id,staff_id,device_id,feature,model,'pending',0,0,0,reserve_points,0,json.dumps(snap,ensure_ascii=False),'',utcnow(),''))
            return {"id":rid,"request_id":request_id,"frozen_points":reserve_points,"snapshot":snap,"wallet_id":campus['wallet_id'],"duplicate":False}

    def settle(self, request_id:str, input_tokens:int, output_tokens:int, *, transaction=None) -> dict[str,Any]:
        with (nullcontext(transaction) if transaction is not None else self.db.transaction()) as conn:
            req=conn.execute("SELECT * FROM ai_requests WHERE request_id=?",(request_id,)).fetchone()
            if not req: raise BillingError("计费请求不存在")
            if req['status']=='success': return dict(req)
            if req['status'] != 'pending': raise BillingError('请求已经结束')
            snap=json.loads(req['pricing_snapshot']); cost,points=self.calculate(snap,input_tokens,output_tokens)
            if transaction is not None and points > req['frozen_points']:
                raise BillingError('实际用量超出预留额度')
            wallet=conn.execute("SELECT * FROM wallets WHERE organization_id=?",(req['organization_id'],)).fetchone()
            frozen=max(0,int(wallet['frozen'])-int(req['frozen_points']))
            if int(wallet['balance']) < points: raise BillingError("结算时余额不足")
            before=int(wallet['balance']); after=before-points
            conn.execute("UPDATE wallets SET balance=?,frozen=?,updated_at=? WHERE id=?",(after,frozen,utcnow(),wallet['id']))
            conn.execute("UPDATE campuses SET monthly_used=monthly_used+?,updated_at=? WHERE id=?",(points,utcnow(),req['campus_id']))
            conn.execute("UPDATE ai_requests SET status='success',input_tokens=?,output_tokens=?,upstream_cost=?,actual_points=?,completed_at=? WHERE id=?",(input_tokens,output_tokens,cost,points,utcnow(),req['id']))
            conn.execute("INSERT INTO wallet_ledger VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",(new_id('ledger'),wallet['id'],new_id('txn'),'consume',-points,before,after,'ai_request',req['id'],f"{req['feature_code']} / {req['model']}",req['staff_id'],utcnow()))
            return {"status":"success","actual_points":points,"upstream_cost":cost,"balance":after,"input_tokens":input_tokens,"output_tokens":output_tokens}

    def fail(self, request_id:str, error:str) -> None:
        with self.db.transaction() as conn:
            req=conn.execute("SELECT * FROM ai_requests WHERE request_id=?",(request_id,)).fetchone()
            if not req or req['status']!='pending': return
            conn.execute("UPDATE wallets SET frozen=MAX(0,frozen-?),updated_at=? WHERE organization_id=?",(req['frozen_points'],utcnow(),req['organization_id']))
            conn.execute("UPDATE ai_requests SET status='failed',error=?,completed_at=? WHERE id=?",(error[:1000],utcnow(),req['id']))

    async def call_newapi(self, model:str, messages:list[dict[str,Any]], max_tokens:int, temperature:float|None=None) -> dict[str,Any]:
        from .settings import get_new_api_credentials
        config=get_new_api_credentials(self.db); base=config['base_url']; key=config['api_key']
        if not base or not key: raise BillingError('请先在运营后台配置 New API')
        payload={"model":model,"messages":messages,"max_tokens":max_tokens,"stream":False}
        if temperature is not None: payload['temperature']=temperature
        timeout=float(config['timeout'])
        async with httpx.AsyncClient(timeout=timeout) as client:
            res=await client.post(f"{base}/v1/chat/completions",headers={"Authorization":f"Bearer {key}","Content-Type":"application/json"},json=payload)
            if res.status_code>=400:
                body = res.text or ""
                body_lower = body.lower()
                if res.status_code == 524 or ("524" in body_lower and "<html" in body_lower):
                    detail = "上游网关等待模型响应超时；请缩小请求或切换可用模型"
                elif "<html" in body_lower or "<!doctype" in body_lower:
                    detail = f"上游返回了非 JSON 错误页面（HTTP {res.status_code}）"
                else:
                    detail = body[:500]
                raise BillingError(f"New API 调用失败({res.status_code}): {detail}")
            return res.json()
