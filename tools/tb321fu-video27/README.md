<!-- SPDX-License-Identifier: BSD-2-Clause-Patent -->
# iPadOS 27 视频解码自测

本工具在独立进程中用 VideoToolbox 解码仓内合成的 H.264 和 HEVC 无声色块。小样本逐个检查 320 × 192 图像的有效 Y、UV 字节及整段 FNV-1a 值。720p 和 1080p 样本检查每帧及整段的 CRC-32。两条路径都检查 420v 双平面尺寸、时间戳次序、回调数和掉帧标志。输入来自 `patches/video`，不读取相册、应用文件或网络媒体。

`muted25vt` 首轮实机运行用 420v 单属性创建会话，两种编码在两个分辨率下都收到首帧回调错误 `-12911`。尽管硬解属性为真且设备端记录了 4 个有效载荷，应用没有收到可校验的画面。`muted25surf` 对照为输出属性增加空字典 `kCVPixelBufferIOSurfacePropertiesKey = {}`，使缓冲区分配请求与同板 macOS 自测一致。同内核复测四段仍是首帧 `-12911`，仅显式请求 IOSurface 无法解决问题。

`muted25copy` 改成复制到 IOSurface 后仍是四段首帧回调错误。24A446 的 VideoToolbox 在同步请求返回时，若尚有该帧未完成的回调，可能补发 `-12911`。为检验交付时序，独立构建可加 `--async-decode` 或调用 `build(output_dir, async_decode=True)`。默认继续同步提交。对照版本只增加 `kVTDecodeFrame_EnableAsynchronousDecompression`，每次提交成功后立即在提交线程调用 `VTDecompressionSessionWaitForAsynchronousFrames`，等待完成才校验本帧并释放样本。没有启用时间重排或多帧并发。等待失败计入 `stage=8`，`trace.submit_status` 始终保留解码 API 原始返回值。两种构建共用报告格式，采集时须另记构建选项。

## 离线验证与独立构建

从板级仓库根目录运行。构建使用 Xcode 自带 SDK，独立复算参考值才需要 FFmpeg。

```sh
env -u SDKROOT python3 scripts/make-tb321fu-video-fixture.py
env -u SDKROOT python3 scripts/make-tb321fu-video-hd.py
env -u SDKROOT python3 tools/tb321fu-video27/build.py --host --output build/video27-mac
env -u SDKROOT build/video27-mac default all
env -u SDKROOT build/video27-mac hardware all
env -u SDKROOT python3 tools/tb321fu-video27/build.py --host --async-decode --output build/video27-async-mac
env -u SDKROOT build/video27-async-mac hardware all
env -u SDKROOT python3 tools/tb321fu-video27/build.py --output build/tb321fu-video27
env -u SDKROOT python3 -m unittest discover -s tests -p 'test_ipados27_video*25.py' -v
env -u SDKROOT python3 -m unittest discover -s tests -p 'test_ipados27_iris*.py' -v
```

设备二进制为 arm64e、iOS 27.0、4 KiB 代码签名页。它链接 CoreFoundation、libSystem 和校验快照用的 libz，运行时打开 CoreMedia、CoreVideo 和 VideoToolbox。普通运行只向标准输出写 JSONL。三个可选位置参数依次为模式、图像高度和编码。缺省选择 `default 192 both`，图像高度支持 `192`、`720`、`1080` 或 `all`，编码支持 `264`、`265` 或 `both`。

| 模式 | 选择方式 | 通过条件 |
| --- | --- | --- |
| `default` | 完全沿用系统默认选择 | 图像、时序和回调均正确。另看 `hardware` 确认实际路径。 |
| `hardware` | 要求 VideoToolbox 使用硬解 | 图像正确且 `hardware=true` |
| `iris` | 指定本板 VtHost 发布的 Iris 解码器 ID | 图像正确且 `hardware=true`。系统缺少该 ID 或选择键时报告失败。 |
| `software` | 明确禁用硬解 | 图像正确且 `hardware=false`。若系统省略该属性，则保留 `null` 并返回未证实。 |

`stage=5` 表示会话创建失败，`stage=8..10` 表示提交、回调或时序异常，`stage=11..13` 表示格式或像素读取异常，`stage=15` 表示帧数或内容验证失败，`stage=16` 表示时间预算耗尽。耗时包含等待与回调中的像素校验，只适合作为自测开销。进程退出码 0 表示本模式各项均通过，1 表示有失败或未证实的项目，2 表示参数错误。

## 限时镜像和在线采集

`--timed-probe` 是独立入口，供打包器的 `--live-telemetry --video-probe` 调试镜像单次调用。进程 80 秒超时，依次做两次默认 192p 三帧解码和两次要求硬解的 720p 三十帧解码。四行 JSONL 总长不超过 4 KiB，完成后绑定 `127.0.0.1:43272`，最多等待 22 秒。只接收一次连接，直接发送所有结果后退出，不读取命令、不开外部接口、不将报告写入平板文件系统。主机应在连接成功时立即读至 EOF 并保留最后的换行符。预探测端口会消耗唯一的连接。

iPadOS 限时版在启动后最多等 27 秒，使用 `kern.tb321fu.snapshot27` 与 `../tb321fu-gpu27/Thermal27.h` 校验连续两份快照。在内核逻辑时间 45 至 55 秒之间选一个可运行的时刻。要求 CPU、GPU 都低于 80°C，电池温度有效时低于 43°C，热控没有降额或严重告警。每段前复核，等待过期、温度超限、快照无效或超过时间预算时，后续片段保留 `stage=16` 和 `skip=snapshot|thermal|deadline`。这种跳过不会计作通过。普通命令行保持原来的调用方式。

保存四行原始数据后，传入**同一次启动且在解码完成后**的 768 字节快照或终止 PMSG。

```sh
env -u SDKROOT python3 scripts/tb321fu_ipados27_video.py video.jsonl snapshot.bin
```

脚本核验四条结果的类型、顺序、参考像素值和硬解属性，调用已有解码器复核快照或 PMSG 的 CRC 与关联字段。两次 720p 硬解至少需要 2 个 VT 会话及 60 帧解码载荷。如果默认模式也报告硬解，每段再要求至少 1 个会话和 3 帧载荷。AUX5 是全机累计计数，无法确定每一帧的调用进程，也无法单靠两个文件证明它们来自同一次启动。应在独占测试时记录设备会话和时间。其他 App 的实际播放、AV1、HDR、功耗及持续吞吐需另测。

### 只查询输出池的首帧对照

单独选择 `--video-pool-order` 或 `build(output_dir, pool_order=True)`。该模式不与自动协商、颜色、异步解码或软件对照同时构建。Mac 只接受 `--host-pool-order` 并写标准输出。iPadOS 沿用原 `--timed-probe`、温控检查、一次性回环端口和 4096 字节总上限。没有新增系统统计查询。

```sh
env -u SDKROOT python3 -B tools/tb321fu-video27/build.py --host --video-pool-order --output build/video27-order
env -u SDKROOT build/video27-order --host-pool-order
env -u SDKROOT python3 -B tests/test_ipados27_video_pool_order46.py -v
```

八个新会话均使用系统默认解码器，目标属性只指定 420v。每次仅提交自制 1280 × 720 无声片的第一个 IDR，要求同步出图。两种编码交替执行，各有两组次序相反的对照。H.264 的顺序是 `none1 → read1 → read2 → none2`，HEVC 对应 `read1 → none1 → none2 → read2`。每一对的输入和参数相同。`read` 组仅在提交前通过一次 `VTSessionCopyProperty` 取得 `kVTDecompressionPropertyKey_PixelBufferPool`，检查类型并立即释放。不查询池属性字典、是否共池或黑帧，不主动分配池缓冲区。查询失败仍在原限时内尝试提交。两组均在返回后单独查询硬解标志。

整组工作窗口为 10 秒，额外在查询前后、提交前及返回后检查原温控与时间。系统同步调用无法在内部强行中断。只要到达停止条件，保留已经拿到的计数，后续会话不再提交。停止后的返回不算通过。

每行的 `probe` 为 `pool_order`、`version` 为 1。`t` 为当时采样秒数，Mac 为 0。`us` 为整组累计微秒。`hardware` 只表示系统报告的硬解状态，可能为 `null`。`query` 为 `null` 表示没有查询，已查询时为 `[系统返回码, 对象类型]`。类型 0 表示系统出错或对象为空，1 表示有效像素池，2 表示返回了其他类型。`steps` 是空数组或恰好一项，按下节的九个数记录同步提交与首次回调。仅允许提交和回调标志为零或图像可修改位。

用同目录 `pool_order.py` 的 `parse_pool_order(data)` 解析完整设备回包，Mac 需显式传入 `platform="macos"`。`images` 表示首次回调是否有图，`frames` 表示通过像素核对的帧数。`decode_ok` 同时要求提交成功、恰好一次回调、时间匹配、格式与有效像素正确且未停止。`query_ok` 单独判定，未执行时为 `None`。查询失败不会抹去已经核验的图像。`ok` 在 `decode_ok` 基础上还要求指定的查询成功。无图时即使拿到像素池也不能通过。

### 可选的图像拷贝计数

同时指定 `--video-pool-order --video-raster` 或 `build(output_dir, pool_order=True, raster=True)`，输出同一组八个会话的第 2 版报告。省略 `--video-raster` 继续使用第 1 版。两版共用 `parse_pool_order(data)`，完整的八行必须同版，总长不超过 4096 字节。

第 2 版只在首行增加整组开始前的 `baseline`，每行增加该会话返回并释放后的 `raster`。两组会话都读计数，`none` 组仍不查询像素池。仅平板从 `kern.tb321fu.vtraster27` 只读取得固定 32 字节，依次为 `directSent`、`copySent`、`demtReplies`、`demtErrors`、`demtMissingStatus`、`vtHostErrors`、`visible420`、`otherCopy` 八个无符号 32 位累计值。Mac 不查询系统计数。没有该节点、读取失败、长度不符或读数迟到时返回 `null`，全零数组仍为有效读数。

读计数前后均检查原温控和整组 10 秒时限，触发停止后不再采样。本行停止时 `raster` 为空，已在限时内取得的基线和已核验的图像结果保留。迟到会话不算通过。计数来自全机，可包含其他活动。仅对相邻且两端均有读数的区间观察变化，计数减少时不能确定原因。计数本身不参与图像、像素或像素池验收。

~~~sh
env -u SDKROOT python3 -B tools/tb321fu-video27/build.py --host --video-pool-order --video-raster --output build/video27-raster
env -u SDKROOT build/video27-raster --host-pool-order
env -u SDKROOT python3 -B tests/test_ipados27_video_raster55.py -v
~~~

### 自动协商及预滚

在 95 秒静音实时镜像的 `--video-probe` 上单独增加 `--video-negotiation`。使用系统默认解码器。本模式和异步、软件对照、内核样片、改写视频路径及其他工作负载互斥。沿用同一个端口、时限、温度检查和 4096 字节上限。双片均为工程内自制的无声 720p 输入，不调用播放接口。主机复现命令如下。

~~~sh
env -u SDKROOT python3 -B tools/tb321fu-video27/build.py --host --video-negotiation --output build/video27-negotiation
env -u SDKROOT build/video27-negotiation --host-negotiation
env -u SDKROOT python3 -B tests/test_ipados27_video_negotiation26.py
~~~

按表中顺序每行先 H.264 后 HEVC，八个全新的会话各自最多提交两个样本。第一帧是独立图像，第二帧依赖第一帧。

|模式|目标属性|第一帧|第二帧|
|---|---|---|---|
|`auto`|传入空指针|要求出图|要求出图|
|`420v`|只给像素格式|要求出图|要求出图|
|`auto-preroll`|传入空指针|主动请求无图|要求出图|
|`420v-preroll`|只给像素格式|主动请求无图|要求出图|

按[系统同步提交接口](https://developer.apple.com/documentation/videotoolbox/vtdecompressionsessiondecodeframe%28_%3Asamplebuffer%3Aflags%3Aframerefcon%3Ainfoflagsout%3A%29?language=objc)及本机 iPhoneOS SDK 的 `VTDecompressionSession.h` 和 `VTErrors.h`，禁用异步和重排。预滚仅在第一个样本上给 `kVTDecodeFrame_DoNotOutputFrame`。此时期待一次无错、无图回调。即使没有第一张输出，第二帧的 PTS 仍为 1/30 秒，像素与第二份参考比较。无图绝不增加成功出图数。每个要求出图的样本都须输出 420v、尺寸和两平面布局正确、只读锁定及解锁成功、逐帧有效像素 CRC32 匹配。若系统自动选到另一格式则保留结果并将像素验证标为未通过。此情况不能当作没有图像。

`probe=negotiation` 的每行记录 `mode,codec,t,hardware,stage,status,skip,steps,host` 和平台。每次提交的九个数依次为返回状态、返回标志、回调数、首次回调状态、回调标志、是否有图、时序位、所查像素格式、像素是否已核验。时序位 1、2、4 各指来源、时间戳、时长匹配。回调数为零时后六个位置保留零，不能解释成成功回调。未检查格式记作 0。`host` 可为 null，或本次启动全机的会话、输入、输出、丢弃、跳过、错误、直接送出、复制送出累计值。不能单凭计数把某个会话归到某个解码器。

当前会话首次失败即结束。遇温控、快照或总计十秒的时间限制，不开始后续提交，余下会话记作跳过。同步调用可能晚于限时返回。全部通过应有 16 次提交、16 次回调、12 张已校验图像，每张 1,382,400 字节。硬件属性另列。旧四行报告继续按原规则解析。

### 同一进程的 JPEG 与视频颜色对照

在 95 秒静音实时配置上选择 `--video-probe --video-colors`，与其他视频模式及独立压力任务互斥。沿用 45、50、55 秒起点、原温控与快照检查、整项六秒和 4096 字节限制。只读取固定无声样本，不创建播放会话。板仓内的离线回归命令为 `env -u SDKROOT python3 -B tests/test_ipados27_video_colors26.py`。

固定输出六条 JSONL。前四项使用同一份 320 × 192、1863 字节的 JPEG，依次为 ImageIO、请求关闭硬件加速的 VideoToolbox BGRA、自动选择的 BGRA 与 420v。最后两项为 720p H.264 和 HEVC 首张 IDR 的自动 BGRA。硬件属性只有查询成功时才有布尔值。`-12900` 表示该属性不受支持，不能据此确定软件或硬件路径。

- `us` 是从本轮开始累计的微秒数。`skip` 独立记录超时、温控或快照条件。已完成核验后遇到停止条件，也保留核验数据。
- `submit` 为提交返回码和标志。`output` 依次记录回调次数、回调状态、标志、时序位、是否有图和实际像素格式。时序位 1、2、4 分别核对源标记、PTS 和时长。没有图时不把格式或像素占位零当作测量。
- `pixels` 记录布局、加锁状态、解锁状态、核对点数及两组最大色差。使用同一整组 48 个点对照 BT.601 与 BT.709，至少一组最大误差不超过 5。JPEG 的 RGB 路径两处均填直接 RGB 参考误差。
- `stage` 为 0 表示图像通过，2 至 5 为格式、样本、属性或会话错误，6 至 9 为提交、回调次数、回调状态或丢帧、时间或图像错误，10 至 13 为布局、加锁、解锁或像素错误，16 为门槛阻止运行。ImageIO 无视频提交和回调。芯片侧完成次数不能代替客户端收到图像。

### 划分提交、回调与内核交付错误

每段结束时只读一次 `kern.tb321fu.vtdelivery27`。若内核未提供完整的 24 个无符号 32 位字段，则沿用原 JSONL 格式。读取成功时，`delivery` 保存原始累积计数，`trace` 记录本段 API 提交次数、提交与回调各自的错误次数、首次异常的状态和 flags。某侧无错误则保留该侧第一次调用的值。`callback_image` 为 `null` 表示没有回调，为 `false` 表示收到回调但图像为空。提交状态为零不能代替回调成功。

主机 `evaluate()` 按模式和编码展开计数，将 `demtLastError` 和 `dbufLastError` 还原为有符号 OSStatus。对照相邻片结束时的 `directSent`、`copySent`、`dbufReplies`、`demtReplies` 与各自错误数，可以区分输出槽方式和客户侧答复。发送成功仍可能收到客户侧错误。计数是从启动开始累计的，采样期间也可能有其他进程在解码。

### 首帧出错后检查同一会话的黑帧

`muted25cvt` 和 `muted25casync` 都在提交成功后得到首帧回调 `-12911`、图像为空，四片合计 26 个 Dbuf 和 4 个 Demt 回复均无错误。24A446 的远端回调把时间戳解析、接收器初始化、像素缓冲区导入等多处错误归到同一状态。公开的 `VTDecompressionSessionCopyBlackPixelBuffer` 也会经过接收器和图像导入，有机会返回更具体的错误码。

仅限 iPadOS 限时版默认 320×192 会话。首帧提交成功、回调状态非零且图像为空时，提交线程在返回或异步等待完成后复核热控，再向仍有效的会话取一次黑帧。720p、正常解码、提交失败和等待失败都不执行此检查。检查不会读取用户内容或增加解码帧数。其耗时计入本次失败提交，`black.us` 单独记录额外调用的耗时。

| 可选 `black` 字段 | 含义 |
| --- | --- |
| `gate` | `ready` 表示尝试取黑帧，`thermal`、`snapshot`、`deadline` 或 `unavailable` 表示跳过 |
| `pts`、`duration` | 原始错误回调的时间戳和时长分别是否等于 0 和 1/30 秒，时间无效时为 `null` |
| `status`、`image` | 取黑帧的原始 OSStatus 与是否收到图像，跳过时均为 `null` |
| `surface`、`shared` | 图像是否有 IOSurface 和客户端是否与解码器共用像素缓冲池，无法确认时为 `null` |
| `width`、`height`、`format` | 黑帧尺寸和像素格式整数，未检查时为 0。420v 为 875704438 |
| `lock`、`unlock` | 只读锁定和解锁的 CVReturn，未执行时为 `null` |

`evaluate()` 在 `black` 和 `skipped` 中按模式和编码汇总诊断。黑帧成功只能证明该会话的合成图像可交付，仍需检查真实帧的时间戳、像素、校验和与硬解属性。黑帧失败也可能来自会话自身的错误状态。旧版未记录这些字段的报告仍可回放。

### 可选软件解码对照

用 `build(path, compare_software=True)` 或构建参数 `--compare-software` 选择独立的 12 帧限时对照。交互命令保持原样。默认构建仍执行原来的 66 帧测试。

对照版四段都只请求 420v，依次执行 software H.264、software HEVC、default H.264、default HEVC。每段均为相同来源的 320×192 三帧。软件组只设置 `kVTVideoDecoderSpecification_EnableHardwareAcceleratedVideoDecoder=false`，默认组完全由系统选择。两组均省略 IOSurface 属性键，系统仍可使用共享缓冲区。软件组要求像素、帧数、回调均正确且明确得到 `hardware=false`。即使三个画面都正确，`hardware=null` 也无法确认解码器类型。

`parse_video()` 按四行都存在的 `probe="software"` 校验协议和片段顺序。第一行 `baseline` 是首段前的 24 个累计值，读取失败记为 `null`。每段的 `delivery` 是段末快照。报告接近 4096 字节时优先保留这些字段和 `trace`，可省略失败后的可选 `black`。

`evaluate()` 按相邻快照计算 `delta`，两个最后错误码只比较是否变化。软件组及明确使用软件的默认组必须没有 Iris 活动。报告硬解的默认片要求 1 个会话、3 帧输入和输出、3 次直接或复制交付、3 次 Demt 回复、至少 3 次 Dbuf 回复、对应的 dfrm 请求与回复，且没有新增错误或退帧。缺读不会跨段相减。类型未知、计数倒退或出现其他活动都会在 `delta_issues` 标明。全机计数无法独立归因，需结合单次启动的相同时间窗和 AUX5 复核。对照通过只说明这 12 帧，不能代替 720p 或持续硬解测试。

### 可选 720p 首帧证据与空会话对照

默认四片完成后只读一次 `kern.tb321fu.vtfixture27`。老内核没有该项，或返回长度不符合 8 个 uint32 时，保留原报告。软件对照不读取此项。末行 `fixture` 存在时，离线 `evaluate()` 将其展开为 `avcMatched`、`avcPassed`、`avcMismatch`、`avcInvalid` 以及对应的四个 `hevc` 字段。每个编码至多匹配一个 1280×720 首帧。输入完整匹配后才可能出现通过、不一致或无法安全检查三种结果。仅匹配但尚无结果、全零、字段缺失须区分。报告不含像素或码流。内核首帧比对通过仍需应用实际收到并核验所有画面。

先保存 `fixture`，再在剩余预算和热控允许时申请三个全新会话。JPEG 只提供几何信息，H.264 只使用自制 320×192 样本的参数集。三者都不提交压缩帧。依次检查取黑帧、池共享属性、输出池是否声明 IOSurface，以及能否从该池申请一个像素缓冲区。只检查缓冲区元数据，不读池中未初始化的像素。最后一段 `delivery` 采自附加实验之前，随后的全机 AUX5 可能包含这些额外会话。

可选 `pool` 中的 `jpeg420v`、`avc420v`、`avcBGRA` 按顺序给出结果。离线展开后的 `format`、`create`、`black`、`sharedStatus`、`poolStatus`、`allocate` 为各自的原始状态码，未调用时为 `null`。`shared` 表示共用输出池，`surfaceKey` 表示池属性是否包含 IOSurface 键。`blackImage` 和 `poolImage` 中 0 为无图，1 为格式或尺寸不符，2 为符合且无 IOSurface，3 为符合且有 IOSurface。附加实验最多等待 1 秒，且不延长原 20 秒工作预算。提前结束时 `stop` 记录原因。若回包空间不足，优先保留原四片和 `fixture`，可省略 `pool`。

## AV1 首次提交与空闲重播

本地 Iris33 的 AV1 队列与上游有所不同。参考 [QcomIris 3944d59](https://github.com/UniXNU/QcomIris/commit/3944d594347d39c4723e6fb41ac37018483e13e5)，板级构建仅向暂存的 `VtHost.cpp` 应用 `package/iris33/Tb321fuAv1Order.patch`。输入自带时间单元分隔符时，配置序列头插在分隔符之后。重播缓存保存原始 OBUs，避免第二次拼接时遗漏或重复起始内容。ASan 和 UBSan 测试运行真实扫描、组包、缓存与重播代码。该测试只验证字节顺序，当前 66 帧设备自测覆盖 H.264 和 HEVC。

### 可选首帧失败后的同布局分配对照

单独选择 `--video-probe --video-layout`，或调用 `build(output_dir, layout=True)`。与其他视频模式互斥。只做一次未预查输出池的 720p H.264、420v 同步首帧核验，使用原来的固定无声 IDR、像素 CRC、温控和 10 秒工作上限。设备沿用 `--timed-probe`，只发送一条 JSONL，整份不超过 4096 字节。没有新内核接口。普通主机单测可执行 `env -u SDKROOT python3 -B tests/test_ipados27_vt_layout62.py`，只用合成元数据。

仅首次提交成功、恰好收到一次同步回调、返回 −12911、无图、来源和时间戳正确且无异常标志时，才在同一会话释放前继续。附加观察最多 500,000 微秒，每一步重新检查温度和时间。晚返结果不采信。只允许普通分配错误 −6662、−6690 之后进入下一项独立对照，访问拒绝或其他错误立即停止。无重试，不向会话提供替代缓冲，不读取未初始化像素或表面标识。

| 条目 | 会话与属性 |
| --- | --- |
| A | 在该次失败会话的真实输出池申请一次缓冲 |
| B | 独立新池，匹配核实过的公开几何与对齐要求，另加空 IOSurface 属性字典 |
| C | 另一独立新池，沿用 B 的几何、格式与对齐，省略表面属性键 |

省略键不能保证缓冲区没有 IOSurface。B、C 仅复用可验证的公开几何键。若原池未显式要求表面或另有未复用的键，不可把 B 视作原池等价物。即使所有键均能解释，独立池也不能证明与原会话共享分配器。各项只表明失败后的即时分配情况，不代表回调出图、跨进程交付、硬解或前台可播放。

`pool_order.py` 的 `parse_layout(data, platform="ipados")` 返回单元素列表。使用 pool_order v1 的首条结构，`probe="layout"`、`mode="none1"`、`codec=264`、`query=null`。原来的解码结论、硬件属性和步骤均独立保留。附加字段 `layout` 未触发时为 null，触发后为以下对象。未执行或超时未完成的条目为 null，原始 API 状态码均为 int32。

| 字段 | 口径 |
| --- | --- |
| `stop`、`us` | 全部观察完成时 stop 为 null。budget 是 500 毫秒局部截止，thermal、snapshot、deadline 是原门槛，error 是属性、分配或布局异常，attributes 表示无法安全提取公开几何，resource 表示构造字典失败。us 为观察本身耗时，含清理，已经计入顶层耗时 |
| `hw_status` | 提交后查询系统硬解属性的返回码。属性接口不可用时为 null，不能继续观察 |
| `shared`、`pool` | 分别是 PixelBufferPoolIsShared 和 PixelBufferPool 的 [返回码, 对象分类]。分类 0 为空或错误。shared 的 1、2、3 为假、真、异类，pool 的 1、2 为有效池、异类 |
| `attrs` | [格式形态, 行对齐, 平面对齐, 底部扩展, 表面键, 未复用键数]。只接受 1280×720 和 420v，形态 1 为单值、2 为单元素数组。对齐缺省为 0，显式值为二幂，上限分别 4096、16384。底部扩展 0 至 32，其他边非零则停止。表面键 0 未指定、1 空字典，非空字典不复制。属性总数最多 64 |
| `a`、`b`、`c` | 各为 [建池返回码, 取缓冲返回码, 对象分类, Y 行距, UV 行距, 底部扩展]。A 复用实际池故没有建池码。分类 0 无对象、1 布局错误、2 有效无表面、3 有效带表面。仅后两项报告实际两平面行距与底部扩展，其他分类的三项均为 0 |

### 可选的公开属性拒绝原因

同时指定 `--video-layout --video-attrs`，或调用 `build(path, layout=True, attrs=True)`。保留布局对照的时限、热控、分配条件及验收判据。仅当原检查因属性不合规而停止时，读取固定十个公开字段的有界摘要。拒绝后仍不执行 A、B 或 C，不另外建立固定几何的池。没有公认的原池几何时，固定常量不能代表原池。

该模式使用 `probe="layout"` 和 `version=2`，只增加顶层 `evidence`。用 `parse_layout(data, attrs=True)` 或 `parse_attrs(data)` 解析。原 `parse_layout(data)` 仍只接收 v1。除 `layout.stop="attributes"` 外，摘要必须为 null。读取时若达到截止时间或热控门槛，丢弃迟到的摘要。原始字典、键名、未列出的格式编号、表面属性内容和地址均不输出。

| 摘要字段 | 含义 |
| --- | --- |
| `count` | 属性总数 0 至 64。−1 表示无字典或对象类型不符，65 表示超过上限。这两种情况均不读取键，其他字段用缺省值，不能据此判定缺了哪些键 |
| `size`、`align`、`extended` | [宽, 高]、[行对齐, 平面对齐]、[左, 上, 右, 下]。整数 0 至 16384 原值记录。−1 表示缺失，−2 为非整数类型或浮点，−3 为整数越界。这只是摘要范围，各项能否用于建池仍遵循旧门槛 |
| `format` | [形态, 长度, 分类掩码]。形态 0 缺失、1 整数、2 数组、3 其他类型。缺失或异类单值的长度与掩码均为 0，整数长度为 1。数组长度 0 至 16，17 代表更多，超过上限不读任何元素且掩码为 0。掩码按位合并 1 表示 420v，2 表示 420f，4 表示 BGRA，8 表示其他整数，16 表示非整数元素。含 420v 的多项列表仍拒绝 |
| `surface` | 0 缺失，1 空字典，2 非空字典，3 其他类型。该键与共享池状态、实际缓冲是否有 IOSurface 分开看 |
| `reason` | 多个字段不符时，按 source、count、format_list、width、height、format、row、plane、bottom、left、top、right、surface 顺序选首个展示。接收端根据摘要复算。这一项只说明为何本工具停止对照，不能用来解释 VideoToolbox 的 −12911 |
