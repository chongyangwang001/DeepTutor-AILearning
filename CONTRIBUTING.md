# 贡献指南

感谢你关注本项目。欢迎提交 Bug 修复、功能改进、文档、测试和部署经验。

## 开始贡献

1. Fork 或克隆仓库。
2. 从最新代码创建功能分支：

```bash
git checkout -b feature/short-description
```

3. 修改代码并补充必要测试。
4. 提交前确认没有密钥、数据库、学生数据、教材文件或构建产物。
5. 推送分支并创建 Pull Request。

## 修改范围建议

- 平台、机构、校区和学生权限必须保持清晰边界。
- 服务端 API Key 不得进入浏览器、日志、错误信息或提交记录。
- 计费、余额、预冻结、结算和调账逻辑需要考虑幂等性和事务一致性。
- 账号、教材和题库删除需要保留必要的审计关联，避免破坏历史数据。
- 学生端保持中文、简单和移动端可用，不要把平台配置暴露给学生。
- 教材解析和 AI 生成流程应保留可重试状态，并显示可理解的失败原因。
- 新增依赖或复制第三方代码时，必须核对许可证并更新 `THIRD_PARTY_NOTICES.md`。

## 本地验证

```powershell
.\.venv\Scripts\python.exe -m compileall deeptutor deeptutor_cli
.\.venv\Scripts\python.exe -m pytest

Push-Location web
npm run build
npm run test:node
npm run lint
Pop-Location
```

如果改动涉及学生流程，至少手动验证学生登录、教材绑定、学习情况选择后开始测评、作答交卷、判卷后续任务，以及知识图谱在桌面端和手机端的滚动、缩放和节点交互。

## Issue 与 Pull Request

Issue 请尽量包含操作系统、Python/Node.js/浏览器版本、复现步骤、预期结果、实际错误信息或脱敏日志，并说明是否涉及教材、模型、计费或权限。

Pull Request 请说明改动目的、主要文件、数据库结构/环境变量/接口变化、已运行的测试命令，以及是否需要迁移历史数据或重新启动服务。

## 许可

提交到本项目的代码和文档应兼容 [Apache License 2.0](LICENSE)，不得引入无法公开分发的第三方代码或资料。
