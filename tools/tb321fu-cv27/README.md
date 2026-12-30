<!-- SPDX-License-Identifier: BSD-2-Clause-Patent -->
# iPadOS 27 本机 IOSurface 重建检查

这个小工具用公开 CoreVideo、IOSurface 和 CoreFoundation API 分离像素缓冲区问题。24A446 的普通视频帧回调在解析时间戳、初始化共享像素接收器或导入图像失败时，都可能报告 `-12911` 和空图像。板上 `muted25cvt` 同步测试中，四段视频的 `Demt` 均获成功应答，应用回调却带错误且 `flags=0`。本检查绕开编解码器，用本进程新建的合成 420v 图像分别测试两条重建路径。

| 可见尺寸 | 平面对齐字节 | 底部扩展行 | 每次检查的有效字节 |
| --- | ---: | ---: | ---: |
| 320 × 192 | 4096 | 0 | 92160 |
| 1280 × 720 | 4096 | 16 | 1382400 |
| 320 × 192 | 256 | 0 | 92160 |
| 1280 × 720 | 256 | 0 | 1382400 |

所有布局请求空的 `kCVPixelBufferIOSurfacePropertiesKey` 字典和 128 字节行对齐。源缓冲区只向可见 Y、UV 区域写入固定图案。第一条路径直接以该表面调用 `CVPixelBufferCreateWithIOSurface`。第二条只在本进程内用 `IOSurfaceCreateMachPort` 与 `IOSurfaceLookupFromMachPort` 往返同一表面，核对 ID 后重建。两次重建只传非零的底部扩展行数，检查格式、可见尺寸、扩展行、平面、步长、内存范围及所有可见像素。不会遍历其他表面或发送端口。进程内回环通过后，仍需单独验证远端媒体服务和真实解码。

## 第 26 轮的独立观测版

默认仍为 v3。仅为 v4 诊断构建，将 `ipados/tb321fu-ipados27-cv-self-observe.patch` 临时放在 `patches/xnu-12377/ipados-series` 的末尾，重新构建内核并用 `--cv-probe --cv-surface` 打包。只接受单项、静音、95 秒自动返回的 RAM live 采样。打包脚本要求诊断内核和对应选项同时出现。完成后从系列移除该行，重建普通内核。不要从此诊断构建制作常用包。

观测器由本工具第一次读取时绑定当前进程。它只对本工具在运行期间使用公开 API 的结果累计计数。没有写接口，没有记录端口、方法编号、输入输出数据或其他进程信息，原有授权检查和调用结果保持不变。进程进入 main 之前的动作不在统计范围内。只有已识别的类名才计入表面相关的子集。

五次取样依次为进入工具、等待结束、首次 16 KiB 申请后、原 v3 检查后和两组 Metal 兼容性属性检查后。`observe.read_errno` 非零表示对应记录缺测，该行全零不代表未发生调用。`observe.stats` 各行的列序固定如下。

|下标|内容|
|---|---|
|0、1|单服务查找次数、命中 IOSurface 根服务次数|
|2、3|打开服务次数、其中根服务次数|
|4、5|根服务创建客户端返回次数及最后一个非零返回值|
|6、7、8|根服务到达正常返回点的次数、其中成功次数、最后一个非零返回值|
|9、10、11、12|到达方法返回点的次数、其中根客户端次数、其失败次数和最后一个非零返回值|

只记录公共返回点能看到的结果。提前退出、缓存、其他调用路径均可能影响计数差，不能仅凭零次或一次计数差判定具体拒绝原因。整数返回值以无符号 32 位保存。两个独立的 64 × 64 BGRA 对照都设置 Metal 兼容性，仅第二组附加空的 IOSurface 属性字典。`observe.metal` 按组排列返回值、获得缓冲区、持有表面、几何格式正确四项。第一组允许普通内存。负数 −2147483648 表示未能构建属性字典。两组均不执行 GPU 绘制。

主机可以用 `build.py --host --surface --output /tmp/cv-control26` 编译，再以 `--host-test` 运行。Mac 缺少此诊断内核时应出现缺测状态和非零退出码。主机结果始终标记为 macOS，不能当作平板记录。

## 构建与验证

在板级仓库根目录执行。

```sh
env -u SDKROOT python3 -B tools/tb321fu-cv27/build.py --host --output build/cv27-mac
env -u SDKROOT build/cv27-mac --host-test
env -u SDKROOT python3 -B tools/tb321fu-cv27/build.py --output build/tb321fu-cv27
env -u SDKROOT python3 -B -m unittest discover -s tests -p test_ipados27_cv27.py -v
```

打包器使用 `build(output_dir)` 生成签名的 `bin/tb321fu-cv27`。iPadOS 入口仅接受 `--timed-probe`，延迟 35 秒后运行，最多等待一次 40 秒的本机连接，只向 `127.0.0.1:43276` 的首位本机客户端发送一行不超过 4096 字节的 JSON。进程在 79 秒时自动终止。无需命令输入、文件、额外权限、音频或界面。

## 判读报告

`protocol.py` 的 `parse_cv(data)` 接收包含尾换行的 iPadOS 原始字节。有效报告的 `status` 为 `ok` 或第一处未通过的检查类别。只有所有布局均通过才会返回 `ok=true`。Mac 对照输出带 `platform=macos`，设备解析器会拒绝。

各布局的 `source`、`direct`、`port` 按顺序记录阶段、原始 CVReturn、已写入或已读回的有效字节数、错字节数。没有 CVReturn 的失败以阶段名识别。`layout` 和 `planes` 表示尺寸、格式、扩展行或平面布局异常，`rewrap` 表示重建失败，`export` 和 `import` 表示本机端口往返失败，`pixels` 表示内容不符。源失败时两种重建均为 `skipped`。

`attrs` 表示创建属性中的 IOSurface 字典类型正确。`values` 表示在自己的表面上添加一个测试附件后，能从 `IOSurfaceCopyAllValues` 返回的字典中读取相同值。测试附件在重建前移除。不可变几何信息用 IOSurface 和 CoreVideo 的专用读取接口分别核验。

### v2 小对象分配对照

实机 `muted25dapp` 的四种布局均在 `CVPixelBufferCreate` 返回 `kCVReturnAllocationFailed`（`-6662`）。24A446 的 CoreVideo 在分配对象、计算内存布局、申请普通内存或创建 IOSurface 失败时均可返回这个值。v2 保留原有四组 `cases`，在 `controls` 中增加以下逐次释放的小对象检查。解析器仍按原有 2048 字节上限接收 v1。

| 字段 | 检查 |
| --- | --- |
| `page_size` | 本进程通过 `getpagesize()` 取得的页字节数 |
| `available_bytes` | iPadOS 调用一次 `os_proc_available_memory()` 得到的进程脏内存剩余额度。非应用进程也可能得到 0，不能据此断定物理内存耗尽。Mac 对照固定为 0。 |
| `memory_ok`、`bytes_bgra` | 对 16 KiB 对齐的 16 KiB 自有内存逐字节写读，再用它创建 64 × 64 BGRA 缓冲区 |
| `plain_420v`、`plain_bgra` | 128 × 128 420v 和 64 × 64 BGRA，不指定属性。依实际结果记录表面是否存在。 |
| `surface_420v`、`surface_bgra` | 同尺寸和格式，仅指定空 IOSurface 属性字典 |
| `raw_420v`、`raw_bgra` | 直接调用 `IOSurfaceCreate`，再以表面创建像素缓冲区 |
| `port_420v`、`port_bgra` | 同一表面经本进程端口往返，独立验证像素缓冲区重建 |

各小对象结果依次为阶段名、返回值、缓冲区实际持有 IOSurface 的布尔值。只有 `memory` 阶段可能使用 `posix_memalign` 的错误码。直接表面路径的 `surface` 表示 `IOSurfaceCreate` 返回空，`rewrap` 表示已有表面但创建像素缓冲区失败。原四组均通过且小对象检查失败时报告 `status=controls`。若主检查已经失败，仍应逐项查看 `controls` 定位问题。

### v3 基础表面分配

`muted25dcv` 使用 4096 字节用户页，自备内存、普通 420v 和 BGRA 缓冲区都能成功。需要 IOSurface 的两个小缓冲区均返回 `-6662`，直接创建两种格式的表面均为空。v3 在第一次显式 CoreVideo 调用之前，用仅含 `kIOSurfaceAllocSize` 的字典申请 16 KiB。此后依次运行原四组布局、v2 对照及另外四组基础分配。各表面只创建一次，取公开属性后立即释放。

| `iosurface` 字段 | 创建参数或观测内容 |
| --- | --- |
| `size16`、`size4` | 仅指定 16384 或 4096 字节，无尺寸及像素格式 |
| `unformatted` | 64 × 64，每元素 4 字节，省略像素格式和行跨度 |
| `auto_bgra` | 在相同尺寸基础上指定 BGRA |
| `aligned_bgra` | 再用 `IOSurfaceAlignProperty` 得到行跨度并指定总大小。所需行跨度小于 256 或大于 1024 时记录 `limit` 并跳过，显式申请上限 64 KiB |
| `type_ok` | `IOSurfaceGetTypeID()` 返回非零，只说明可取得类型 |
| `maximum` | `IOSurfaceGetPropertyMaximum` 报告的宽、高、行字节上限，0 可表示未预设上限 |
| `alignment` | `IOSurfaceGetPropertyAlignment` 报告的行字节、平面行字节和起始偏移对齐要求 |
| `aligned_row` | 对 256 字节行跨度应用系统对齐规则后的结果 |

每次创建记录 `[阶段, errno, 实际分配字节, 行字节, 宽, 高, 像素格式]`。`create` 表示返回空指针，`layout` 表示已取到对象但其属性与请求不符。iOS SDK 的公开接口没有保证设置 `errno`，所以只将调用前清零、调用后立即读出的值作为附加观测。Mac 对照中首次创建成功也曾读到 2。即便类型和对齐查询正常，也要以实际创建结果判定能否分配。工具不查询他人表面，不打开其他驱动连接，不重试被拒绝的请求。

## 普通像素缓冲的单项对照

只在带有 `--muted --live-only --live-telemetry --autoreset 95` 的原有限时引导上选 `--cv-probe --cv-transfer`。不得与其他探针或 `--cv-surface` 合用。不改内核配置，不请求 IOSurface，不访问相册或网络，也不播放。普通构建仍为 v3。

v5 观察四种 1280×720 普通内存分配，依次为 420v、BGRA、池 420v 与池 BGRA。随后用 `VTPixelTransferSession` 对已知源逐字节核对等尺寸 420v 复制和 BT.709 视频范围转 BGRA。只检查可见区域，复制和 alpha 必须精确，RGB 允许相差 1。表面字段仅说明系统是否自行附带。保留首次失败阶段、系统返回值、已核对字节、差异、超差数与耗时。六项完成且无超差才可能通过。该测试不能证明系统解码器能回调有效帧，不能代表实际呈现或播放器兼容性。

进程启动后按每秒一次读取现有系统快照，见到系统第 30 秒或其后的有效记录即结束等待，最多等 35 秒。随后以 250 毫秒为间隔最多等 27 秒。两段均按单调时钟限时，不以客户端启动时钟代替系统时刻。第 45、50、55 秒只选相邻快照的后一点，校验三段 CRC、附属记录关联、时间和热计数，等待 CPU 和 GPU 均低于 80°C 且为正、未进入临界热状态、限速为 100%。有电池温度时要求为正且低于 43°C。工作预算 1 秒，框架同步调用返回后再次检查，保留原看门狗和 95 秒回程。超时、过热或缺拍时保留已完成的行，未完成行记空。主机回放需要绑定对应的两份主采样。Mac 仅用私有目录的 `build.py --host --transfer --output <路径>` 和该程序的 `--host-test` 核对已知像素，其零时间和温度不可导入设备报告。
