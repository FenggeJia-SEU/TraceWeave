# TraceWeave · 多设备通信日志诊断

[English](README.md) · [C++ 采集示例](examples/emit.cpp) · [报告截图](docs/demo.png)

一条指令响应慢，究竟是到达晚，还是到达后迟迟没有开始处理？TraceWeave 按消息编号关联多个应用日志，分解传输、排队和处理耗时。可在浏览器离线展开每条消息，查看对应的 CSV 行号。

## 0.2 新增 DDS 快照诊断

支持直接分析多无人机项目的 `feed.log` 和 `dds-dashboard-recording/1` 格式的 JSON 录制文件。执行 `traceweave dds --demo` 生成合成案例，打开 `out/dds/report.html`，悬停可查看对应行号。使用自己的日志时执行以下命令。

```sh
traceweave dds --input feed.log --stale-ms 250 --gap-ms 300 --fail-on stale --out out/feed
```

状态年龄等于快照观测时间减去源状态时间，包含采样等待和可能的时钟误差。三份 ZRDDS 仿真记录共 566 帧，按设备和场次计算，P95 在 108 至 109 毫秒之间。原始记录未公开。[适配说明与验证数据](docs/dds.md) · [示例截图](docs/dds.png)

## 复现三设备实验

在 Python 3.10 或更高版本的环境中执行以下命令，运行时只依赖标准库。

```sh
python -m pip install .
traceweave demo --out out
```

打开 `out/report.html`，搜索 `uav-03` 并展开第 19 条消息。总耗时 42.3 毫秒，其中传输 3 毫秒、排队 36 毫秒、处理 3.3 毫秒，优先检查接收端调度。数据完全由程序生成。

```sh
traceweave analyze out/sample/base.csv out/sample/uav-01.csv out/sample/uav-02.csv out/sample/uav-03.csv --sync out/sample/sync.csv --reference base --budget-us 25000 --fail-on over_budget --out out/check
```

这条命令会检测出 4 条超时消息并返回 1。通过返回 0，参数或数据错误返回 2。需要完整阶段时追加 `--fail-on missing`。消息缺失也可能是漏记日志，不能单凭这一点判定网络丢包。

## 接入自己的日志

CSV 表头必须是 `session,source,target,seq,stage,time_us`。会话、源设备、目标设备和序列号共同标识一条消息。不同数据流和序号重置时使用不同会话。发送端记录 send，接收端记录 receive、start、finish，时间单位均为微秒。可以直接使用 [C++17 头文件](include/traceweave.hpp) 或从现有日志导出。该工具不直接解析厂商私有格式。

跨设备计算需要统一时钟。默认只计算同一设备内的时间差。确知时钟一致时才使用 `--assume-synced`。也可提供四时间戳校准表，格式见英文说明。工具取往返耗时最小的记录估算固定偏移，报告误差范围。存在时钟漂移或跳变时应分段分析。

HTML 默认展示最多 250 条记录，优先展示异常和耗时最长的消息。完整数据保存在 `report.json`。百分位按每个区间独立统计，缺失、重复或负耗时区间不进入该项统计。原始时间、文件名和设备名会进入报告，分享前请自行检查。

执行 `python benchmark.py` 可复测 10 万个合成事件的关联和统计耗时。分析期间所有事件保存在内存中。
