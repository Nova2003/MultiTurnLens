# τ² 航空适配器

在 MultiTurnLens 根目录执行以下命令。第一次安装需要 PyPI，运行阶段只读本地压缩数据库。公共模拟人物、航班和支付记录均来自冻结版基准。

```bash
python3 benchmarks/setup_tau.py
python3 -m benchmarks.tau2_airline.reproduce
```

`upstream/` 保存冻结版本的原始航空工具和依赖源文件、规则、任务与 MIT 许可证。`db.json.gz` 是完整原始数据库的可逆 gzip 压缩。`source_manifest.json` 记录逐文件 SHA-256 和 Git blob 标识。`results/reference.json` 是原始任务 #1 的目标只读动作回放，不包含策略理解、对话或任务评分。`results/extensions.jsonl` 为 MultiTurnLens 自建实验，不能计入 τ² 官方排行榜。运行会把新结果输出到临时目录，传入 `--output 路径` 可另存。
