# 参与 Math Modeling Agent

## 开发环境

建议使用独立的 Python 3.11 或 3.12 虚拟环境。开发依赖和模型接口可按下列步骤安装。只维护文档类 Skill 时不要求用户安装 Agent。

```sh
python -m pip install -e ".[dev,model]"
python -m pip check
python -m unittest discover -s tests -p "test_python_template_regressions.py" -v
python -m pytest -q -m "not docker" --cov=src/mm_agent
python -m ruff check src tests evals scripts sandbox build_support.py
python -m ruff format --check src tests evals scripts sandbox build_support.py
python -m build
```

用全新环境安装 dist 中的 wheel，并用该解释器执行 `python -I scripts/smoke_wheel.py`。该脚本会从临时目录运行各类示例，检查核验、调价和费用被修改后的拒绝路径。构建无需运行示例或下载模型。

## 修改工具和计划

1. 先为故障补最小回归，输入使用合成数据。原四项模板回归和三种 Skill 安装方式都应继续通过。
2. 在 `contracts.py` 中声明输入和状态，在 `planner.py` 中声明工具、手册章节与依赖。在 `registry.py` 显式注册可信函数。避免动态加载模型建议的文件或命令。
3. 同步添加独立核验、异常与修改证据测试。若需要走受控执行路径，测试确认不可重放、失败不降级到宿主机以及异常时仅保留已有证据。
4. 更新使用说明、图表和证据字段。不要让未核验的模型建议出现在结论中。对外部服务使用模拟 HTTP，真实模型只在明确选定的本机服务上自测，测试不携带私人数据。
5. 模板保持原 Skills 目录和独立可读性。为新模板写清可选依赖和运行条件。手册说明适用场景、参数、边界与可核实出处。涉及论文时只提交有权再分发的内容。

## 复核评测

```sh
python -m evals.run
python -m evals.report
```

默认写入 `build/eval/`，不会覆盖已发布结果。分母、种子和评分约定见[协议](evals/PROTOCOL.md)。评测文件、工具或评分器改变后需要重新生成摘要和逐次明细。公开回归样本经过调试后不能当作新的盲测证据。

真实容器测试需[单独启用](sandbox/README.md)。GitHub Actions 的安装验证只使用合成数据和公开依赖，不需要仓库密钥。请避免在外部贡献的工作流中使用个人凭据或使用有写权限的令牌。

## 提交变更

从新分支提交到本项目的 main，说明目标、最小复现、验证命令、未测范围和风险。请勿加入运行数据库、密钥、模型文件、私人材料或未脱敏的原始日志。提交即同意遵循 [MIT 许可](LICENSE)与[行为准则](CODE_OF_CONDUCT.md)。
