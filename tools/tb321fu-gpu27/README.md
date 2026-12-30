<!-- SPDX-License-Identifier: BSD-2-Clause-Patent -->
# iPadOS 27 离屏 Metal 检查

程序只创建一个 Metal 命令缓冲区。第一张 128 × 64 RGBA8 私有纹理由渲染通道清为不透明红色，第二张写入本地生成的非均匀字节图案。Blit 编码器把两张纹理各读回 32,768 字节。只有命令缓冲区完成、没有 Metal 错误且 65,536 字节全部匹配才通过。这个小样本用于定位设备创建、命令队列、纹理读写及完成指令故障。单次提交耗时含驱动排队、轮询或回调开销，无法代表着色器性能、持续吞吐或桌面帧率。

## 限时设备模式

`build.py` 的 `build(output_dir)` 返回 `bin/tb321fu-gpu27` 路径。交叉构建使用 arm64e、iOS 27.0 和 4 KiB 签名页，无需 Metal 着色器编译工具。板级 Gate 2 打包器的 `--live-telemetry --perf-probe` 组合将程序放入限时镜像，使用 `mobile` 单次启动，参数为 `--timed-probe`。没有界面、音频、用户文件读取、命令输入及设备端报告文件。

26n 及之前在进程启动后固定等待 35 秒，经常落在第二段高负载。当前先等待 8 秒，再用最多 45 秒观察 `kern.tb321fu.snapshot27`。只有内核时标第 50、55 秒才放行，避开 CPU 短测优先选取的第 45 秒。CPU 若晚启动则仍可能重叠。

[共用温度检查](MetalWindow27.h)要求 SUM4、AUX5、RAD1 完整校验。相邻两次发布时间标签相差五秒，经过时间递增且间隔不超过七秒，传感器计数前进，上次有效读取距今不超过一秒。CPU 和 GPU 都须有读数且处于 0 到 80 °C 之间，速度上限 100%，无过温和紧急告警。有电池数据时电池须在 0 到 43 °C 之间。所有温度边界均不含端点。这些条件只用于开发短测，不改变系统保护。

每次复查仍须在允许的时段内，距已接受那批数据的首次观察不超过五秒。新批次须紧邻前一批次，同一批次的三个校验值须全部一致，重复读取不能延长有效期。监督模式中，父进程核验且复查后才允许单个子进程启动。子进程没有父进程的内存记录，先按允许时段和全部温度条件取本进程基准，提交前再次核验。

完成首次核验后在 `127.0.0.1:43274` 等待一次连接，最多 8 秒。没有采集端连接就退出。连接后及提交前分别重查快照与温度。加载框架、设备初始化与编码合计超过 3 秒时停止提交，提交及等待完成的时间预算为 3 秒。进程总时限 79 秒，连接后时限缩短至 8 秒。

默认 `mode=poll`，只看命令状态，未完成时每次休眠 1 毫秒。用 `build(output_dir, callback=True)` 或本工具的 `--callback` 构建对照版，注册一次完成回调，等待信号量后读取状态。两个版本都只提交一次，超时时直接发送失败报告，绝不读取未确认完成的缓冲区。

用 `build(output_dir, copy_only=True)` 或本工具的 `--copy-only` 构建缓冲区拷贝对照版。该版本仅用一次 blit 从一个共享缓冲区复制 32,768 字节到另一个共享缓冲区，使用轮询，跳过纹理、清屏和回调。只有 `work=full` 的成功报告才能证明两张纹理的全部读回都正确。即使 `work=copy` 通过，也无法仅凭这个结果判断底层硬件是否加速了拷贝。

在 Gate 2 打包时，`--gpu-callback` 和 `--gpu-copy` 分别启用回调和拷贝对照，两者互斥。`--gpu-submit inline` 或 `--gpu-submit gcd` 只向该探针进程请求改变 NativeMetal 的提交策略。驱动仍可根据分段、等待条件或资源状态选择异步路径。复盘时应将镜像的 `gpu_submit` 与探针的 `work` 和 `mode` 一同记录。

## 读取第四版 JSONL

未通过首次核验或连接后重查的任务仅发一行失败报告。其余任务在加载系统 Metal 框架前发送 `load`，再依次发送 `device`、`queue`、`buffer`、`command`、`render`、`blit`、`ready`、`commit`。拷贝版省略 `render`。回调版进入等待时另发 `wait`。首次查询状态前发送 `status`，状态变化时发送 `observed`，查询错误前发送 `error`。只有完成且无错误才进入 `readback`。发送终报后关闭连接，再释放命令缓冲区和资源。

主机读取到 EOF，最多 4096 字节。超时或连接重置时只保留已收齐换行符的行。用 `protocol.py` 中的 `parse_gpu(bytes)` 验证，格式错误或时序异常会抛出 `ValueError`。解析器也接受一至三版记录。只有阶段行时返回 `ok=false`、`status=interrupted`，`stage` 表示最后进入的操作。第三版起，中断报告带有最后观测到的 `command`，没有计时及字节核验字段。若连第一行都未收到，仍需排查启动、快照、端口和采集链路。成功解析后仍需检查 `ok`。

设备版在本进程内仅为采用默认处理方式的六种致命信号安装处理器。遇到信号时，尝试在原连接上非阻塞写入一行固定类别，随后恢复默认处理并向当前线程重新发送同一信号。收到这行时，解析器返回 `ok=false` 和 `status=fault`。故障记录中只允许 `fault` 与 `image` 两个枚举。映像按事先确认的少量代码区间在本地判定，不发送地址、寄存器、映像路径或系统日志。类别只说明信号发生时的指令位置，不能单独证明故障来源。系统已有处理器、不可捕获的进程终止、信号行发送失败或 USB 中断都可能只留下阶段行。

| 字段 | 含义 |
| --- | --- |
| `t`、`gpu_mc` | 提交前或拒绝执行时的最近有效内核样本秒数和 GPU 毫摄氏度。快照缺失时分别为 0 和 null |
| `status` | `ok` 表示通过，`snapshot`、`thermal` 表示未满足采样或温控条件。其余失败阶段见 `protocol.py` |
| `init_us`、`commit_us` | 从加载框架到完成编码、从提交到读到终态或超时的墙钟微秒数，包含期间非阻塞发送阶段行的开销。相应阶段未完成时可能为 0 |
| `command` | Metal 命令缓冲区状态。2 表示提交，3 表示调度，4 表示完成，5 表示错误，-1 表示无可用的提交后状态 |
| `error_code` | 命令失败时读取的 NSError 数字代码。0 也可能代表没有错误对象，判定结果需检查 `ok` |
| `fault`、`image` | 仅故障报告含这两项。允许 SIGABRT、SIGBUS、SIGFPE、SIGILL、SIGSEGV、SIGTRAP。类别为 probe、metal、native、objc、dispatch 或 other，SIGABRT 始终使用 other |
| `checked`、`mismatches` | 实际逐字节检查的数量与错误总数。未能读回时均为 0 |
| `clear_errors`、`blit_errors` | 清屏读回和图样往返的各自错误字节数 |

## 可选的子进程退出分类

第五版由 `build(output_dir, supervise=True)`、本工具的 `--supervise` 或 Gate 2 打包器的 `--gpu-supervise` 单独启用。它固定使用全量轮询和默认提交策略。默认构建不创建子进程。

父进程完成温控和回环连接核验后，向采集端发送 `stage=spawn`，以原有 mobile 身份尝试一次 `posix_spawn`。可执行文件固定为 `/usr/libexec/tb321fu-gpu27`，参数固定，环境为空。仅传递父进程已经接受的回环连接。子进程检查真实和有效 UID、连接类型、两端回环地址与本地端口，然后重新读取温度并执行一次第四版任务。父进程只对刚创建的子进程调用 `waitpid`，不查询其他进程，不接收命令。子进程时限为 6 秒，父进程在连接后仍以 8 秒为限。启动失败时不重试，也不会在父进程里补做 GPU 测量。

父进程在连接末尾增加一行 `child` 枚举。只有子进程返回成功终报且父进程确认 `child=exit_ok` 才能通过。权限拒绝返回 `spawn_denied`，系统接口或可执行文件不可用返回 `spawn_unavailable`。若父进程观察到信号终止，解析器给出 `status=child_signal`，例如 `child=SIGKILL`，并保留已有的子进程阶段。仅凭信号类型无法确定终止原因。若父进程发出启动标记后缺少末行，报告为 `interrupted`。若温控在启动子进程前就未通过，父进程直接返回第四版的温控或快照失败报告。

## Mac 对照和回归测试

从板级仓库根目录运行。Mac 程序仅接受 `--host-test`，直接输出一行本机测量，不使用设备采样接口或端口。主机解析器有意拒绝将 `platform=macos` 作为实机报告。

```sh
env -u SDKROOT python3 tools/tb321fu-gpu27/build.py --host --output build/gpu27-mac
env -u SDKROOT build/gpu27-mac --host-test
env -u SDKROOT python3 tools/tb321fu-gpu27/build.py --host --callback --output build/gpu27-mac-callback
env -u SDKROOT build/gpu27-mac-callback --host-test
env -u SDKROOT python3 tools/tb321fu-gpu27/build.py --host --copy-only --output build/gpu27-mac-copy
env -u SDKROOT build/gpu27-mac-copy --host-test
env -u SDKROOT python3 tools/tb321fu-gpu27/build.py --output build/tb321fu-gpu27
env -u SDKROOT python3 tools/tb321fu-gpu27/build.py --supervise --output build/tb321fu-gpu27-supervised
env -u SDKROOT python3 -m unittest discover -s tests -p 'test_ipados27_gpu27.py' -v
```
