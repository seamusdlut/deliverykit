# 宿主适配与验证边界

| 运行工具 | 链接目录 | 手动调用 | 当前证据 |
|---|---|---|---|
| Codex CLI 与 IDE | ~/.agents/skills | $delivery-mode、$automate-delivery | 按[官方说明](https://learn.chatgpt.com/docs/build-skills)配置 agents/openai.yaml，离线检查已覆盖文件与链接，新会话行为待验 |
| Qoder CLI | ~/.qoder/skills，或已验证的共享目录 | /delivery-mode、/automate-delivery | 隔离 HOME 中 skills list 同时识别两个交付入口和 pstack 的 automate-me。实际调用与 IDE 发现待验证 |
| 其他宿主 | 手动指定真实 SKILL.md | 依工具能力决定 | generic 只提供降级说明，尚未提供自动安装和原生日志解析 |

[Qoder CLI 技能说明](https://docs.qoder.com/cli/Skills)记录了专用目录、手动调用声明与状态覆盖。两个入口同时保留 disable-model-invocation 和 Codex 的显式调用策略。不凭列表里的 Enabled 判断已验证隐式调用行为。优先只装 shared，Qoder 看不到时再装专用入口。

宿主识别取决于此次实际运行工具，不能靠机器安装了哪些 CLI 推断。入口定位从真实 SKILL.md 出发，业务路径从用户工作区出发。更换宿主后重新读取项目约束和操作权限。同一业务决定只有来源和适用条件仍有效时才继承。自审不能替代要求独立复核的任务。

## 复盘的兼容范围

[Codex CLI](https://learn.chatgpt.com/docs/non-interactive-mode) 和 [Qoder CLI](https://docs.qoder.com/cli/run-in-scripts) 都有流式输出。以下解析子集是本项目的实验性适配约定，未用私人日志验证。

- Codex 使用 session_meta 头，CLI 也可使用采集时可信包装的 deliverykit.capture 头。后者 payload 有 id、绝对 cwd，可显式标 host 为 codex。裸 CLI 数据缺项目归属则拒绝。
- Qoder IDE 按[官方 Transcript 说明](https://docs.qoder.com/extensions/hooks)识别 session_meta、sessionId、data.meta_type=session_info。使用已确认的 transcript_path，不从目录名推断项目。头部无 cwd 时须有可核实的首条事件，每条记录都要求同一 sessionId 和项目内 cwd。缺少必要字段、身份冲突或混合会话时整份拒绝。无需安装 Hook。
- Qoder CLI 接受含 session_id 与绝对 cwd 的 system/init，或可信封装且 payload.host 为 qoder 的 capture。只映射结构匹配的 user、assistant 工具调用、结果与结束状态。其他版本格式不猜测。
- 统一层按宿主和会话 ID 去重。只有带时区时间戳的用户输入可以提供跨天信号。缺少调用结果不推断成功。跨宿主比较须先确认输入、采集覆盖和指标口径一致，无法比较的字段留空。
- 启用时间仅表示当前链接和规则快照在本机记录过，不能证明使用了该版本。跨目录选择较晚匹配时间，避免把新机器未启用时的历史当作效果证据。

新增宿主先做手动入口发现、只读不写、G1 停点和未授权推送的反例。只有能证明数据归属后才新增日志解析器及合成样例。不要为适配宿主复制六个剧本。
