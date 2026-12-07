# DeepTutor 培训机构商业平台

## 已实现范围

- 平台管理员：机构、校区、员工、设备、钱包、充值、调账、流水、审计和消费报表。
- 多校区：机构总钱包，校区月预算、设备上限和独立用量统计。
- 员工：校区管理员、老师、教务、财务角色；支持账号创建、改名、改密码、停用和每日点数上限。
- New API：服务端使用一个专用无限额度调用 Key，客户端永远不会拿到中转 Key。
- 计费：预冻结、实际结算、失败解冻、幂等请求、价格版本、模型价格、功能倍率、机构系数和固定点数。
- 校区管理端：管理学生账号、员工、校区本地档案和备份。
- 学生端：学生从 `/student/login` 登录后进入 `/student` 学习主页，AI 问答位于 `/student/learn`。
- 页面：`/admin/commercial` 为运营后台，`/campus-admin` 为校区管理端，`/student/login` 为学生登录端。

## 计费公式

```text
消费点数 = max(
  最低消费点数,
  ceil(上游成本 × 每元点数 × 全局倍率 × 模型倍率 × 功能倍率 × 机构价格系数)
  + 固定功能点数
)
```

价格修改会创建新版本，历史请求保存完整价格快照，不会被后续调价影响。

## 必填配置

在运行环境或 `data/user/settings` 对应的进程环境中配置：

```env
NEW_API_BASE_URL=https://new-api.example.com
NEW_API_SERVICE_KEY=sk-server-only-key
NEW_API_TIMEOUT_SECONDS=180
DEEPTUTOR_COMMERCIAL_JWT_SECRET=请替换为至少32位随机字符串
# 可选：DEEPTUTOR_COMMERCIAL_DB=data/system/commercial.db
```

New API Key 应为管理员创建的专用调用令牌，不要使用管理令牌；只放服务端，并在 New API 中限制服务器 IP 和允许模型。

## 首次使用

1. 按 DeepTutor 原有方式启动前后端。
2. 使用平台管理员访问 `/admin/commercial`。
3. 在“机构用户”新增机构，再点击该机构的“创建账号”，创建机构管理员。
4. 点击“进入机构”，或使用机构管理员账号登录 `/organization`。
5. 在机构管理中心点击“新增校区”，填写校区名称、编码、设备上限和首个校区管理员账号。校区及管理员会一起创建；所有校区的设备上限合计不得超过机构总上限（机构总上限为 0 时不限制）。
6. 已有校区若显示“待创建”管理员，点击“创建管理员”补建。完成后点击“进入校区”。
7. 在校区管理中心的“校区员工 → 添加员工”创建老师、教务等账号，在“学生账号”创建学生登录账号。校区管理员也可以直接登录 `/campus-admin`。
8. 为机构充值点数，在“API 与模型”和“计费策略”中配置可用模型及价格，然后在机构页分配校区额度。
9. 学生访问 `/student/login`，登录后进入 `/student`，选择教材、完成测评或使用 AI 问答。

## 数据与安全

- 财务流水只追加，不允许直接删除；错误通过反向调账处理。
- 删除员工采用关闭账号的软删除方式，保留财务和审计关联。
- 客户端 AI 请求由服务端验权、检查余额和预算后再转发到 New API。
- 钱包使用 SQLite `BEGIN IMMEDIATE` 事务，余额与冻结点数在同一事务中更新。
- 生产环境必须启用 HTTPS、设置强 JWT 密钥、限制 New API Key 的来源 IP，并配置数据库备份。

## 关键文件

- `deeptutor/commercial/db.py`：数据库结构与初始化。
- `deeptutor/commercial/service.py`：计费、预扣、结算和 New API 调用。
- `deeptutor/commercial/router.py`：平台管理员和校区客户端 API。
- `web/app/(admin)/admin/commercial/page.tsx`：运营管理后台。
- `web/app/campus/page.tsx`：跳转到学生登录。
- `web/app/campus-admin/page.tsx`：校区管理端。
- `web/app/student/login/page.tsx`：学生登录端。
- `web/lib/campus-local-db.ts`：本地学生、班级和备份数据层。
