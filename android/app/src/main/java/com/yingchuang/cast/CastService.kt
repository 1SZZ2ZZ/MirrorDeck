package com.yingchuang.cast

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.graphics.PixelFormat
import android.hardware.display.DisplayManager
import android.hardware.display.VirtualDisplay
import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioPlaybackCaptureConfiguration
import android.media.AudioRecord
import android.media.MediaCodec
import android.media.MediaCodecInfo
import android.media.MediaFormat
import android.media.projection.MediaProjection
import android.media.projection.MediaProjectionManager
import android.net.Uri
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.SystemClock
import android.provider.MediaStore
import android.util.Log
import android.view.Surface
import android.view.WindowManager
import org.json.JSONObject
import java.util.concurrent.atomic.AtomicBoolean
import kotlin.math.abs
import kotlin.math.hypot
import kotlin.math.min

/**
 * 采集屏幕与播放音频并推送到 PC。
 * 音频走 AudioPlaybackCapture，抓的是“正在播放的声音”，所以手机静音时电脑端照样有声。
 */
class CastService : Service() {

    companion object {
        private const val TAG = "CastService"
        const val ACTION_START = "com.yingchuang.cast.START"
        const val ACTION_STOP = "com.yingchuang.cast.STOP"
        /** 电脑端点了「投屏」：复用现有连接，只补一次录屏授权和编码器。 */
        const val ACTION_START_PROJECTION = "com.yingchuang.cast.START_PROJECTION"
        const val ACTION_REQUEST_PROJECTION = "com.yingchuang.cast.REQUEST_PROJECTION"
        const val EXTRA_HOST = "host"
        const val EXTRA_PORT = "port"
        const val EXTRA_TOKEN = "token"
        const val EXTRA_CODE = "code"
        const val EXTRA_PC_NAME = "pc_name"
        const val EXTRA_RESULT_CODE = "result_code"
        const val EXTRA_RESULT_DATA = "result_data"
        const val CHANNEL_ID = "cast_channel"
        const val REQUEST_CHANNEL_ID = "cast_request"
        const val NOTIF_ID = 1001
        const val REQUEST_NOTIF_ID = 1002

        @Volatile
        var isRunning = false
            private set

        /** 界面/悬浮控件拿它调暂停、截图、传文件；没有在投屏时是 null。 */
        @Volatile
        var instance: CastService? = null
            private set
    }

    @Volatile
    private var net: NetClient? = null
    private var projection: MediaProjection? = null
    private var virtualDisplay: VirtualDisplay? = null
    private var encoder: MediaCodec? = null
    private var inputSurface: Surface? = null
    private var audio: AudioCapture? = null
    private var drainThread: Thread? = null
    private var videoSender: Thread? = null
    /** 参考项目 NectarLink 的做法：视频只排 4 帧，满了就丢，绝不把编码器堵住。 */
    private val videoQueue = java.util.concurrent.ArrayBlockingQueue<VideoFrame>(4)
    @Volatile
    private var dropUntilKeyframe = false
    private val pumping = AtomicBoolean(false)
    private val mainHandler = Handler(android.os.Looper.getMainLooper())
    private var heartbeat: Thread? = null
    // ---- 追剧优化：这些参数由电脑端下发，影响编码器怎么出力
    @Volatile
    private var vfr = true
    @Volatile
    private var hdr = false
    @Volatile
    private var denoiseLevel = "off"
    private var wakeLock: android.os.PowerManager.WakeLock? = null
    /** 所有 JSON 都从这条线程发，主线程只负责创建编码器这类必须主线程做的事。 */
    private val ioExec = java.util.concurrent.Executors.newSingleThreadExecutor { r ->
        Thread(r, "cast-io").apply { isDaemon = true }
    }

    private fun sendJsonBg(obj: JSONObject) {
        runCatching { ioExec.execute { runCatching { net?.sendJson(obj) } } }
    }

    /** 短信、相册查询最慢要几百毫秒，不能占着读循环，单独排队。 */
    private val mediaExec = java.util.concurrent.Executors.newSingleThreadExecutor { r ->
        Thread(r, "cast-media").apply { isDaemon = true }
    }

    /** 会话代号：每次开始都 +1，旧线程看到代号变了就自行退出。 */
    private val session = java.util.concurrent.atomic.AtomicInteger(0)
    /** 每条 TCP 连接一个代号：断开重连后，旧 socket 晚到的回调必须作废。 */
    private val netGen = java.util.concurrent.atomic.AtomicInteger(0)
    /** 重连请求序号：超时提示不能盖掉用户后来发起的新一次重连。 */
    private val reconnectSeq = java.util.concurrent.atomic.AtomicInteger(0)
    private var closing = false
    private var pendingConfig: JSONObject? = null
    /** 拿到录屏授权后先等电脑的画质配置，避免先用旧尺寸起编码器再重建。 */
    private var preparing = false
    /** 4K 编码器起不来时只降一次，避免在同一个尺寸上反复撞。 */
    private var upscaleFallbackTried = false
    private var hdFallbackTried = false

    private var curHost = ""
    private var curPort = 8788
    private var curToken = ""
    private var curCode = ""
    private var curPcName = "电脑"
    private var reconnects = 0
    /** 用户点了「断开连接」：只断链路，保留录屏授权和配对信息，重连不用重新扫码。 */
    @Volatile
    private var softDisconnected = false

    @Volatile
    private var videoFrames = 0L

    private data class VideoFrame(val data: ByteArray, val keyframe: Boolean)

    @Volatile
    private var videoBytes = 0L

    @Volatile
    private var droppedFrames = 0L

    /** 链路一时堵住（高码率/Wi-Fi 抖动）时，先丢几帧把管子放空，别把心跳一起堵死。 */
    @Volatile
    private var linkBusyUntil = 0L

    /** 手机端主动暂停：画面和声音都不发，但连接、心跳留着，恢复时不用重连。 */
    @Volatile
    private var paused = false

    /** 「在手机上播放」：手机声音留在手机，不压音量、不送电脑。 */
    @Volatile
    private var phoneLocalAudio = false

    /** 电脑声音回传的 AudioTrack 播放器；空表示没开「手机作为扬声器」。 */
    private var pcAudio: PcAudioPlayer? = null

    /** 手机→电脑正在传文件：这期间视频丢帧让路，避免两个大流量互相挤。 */
    @Volatile
    private var transferring = false

    /** 最近一次 ping 的发出时间，用来算往返时延。 */
    @Volatile
    private var pingSentAt = 0L
    private var fileReceiver: FileReceiver? = null

    // 当前编码参数
    private var outW = 1080
    private var outH = 1920
    private var fps = 30
    private var bitrate = 8_000_000
    private var codecName = "h264"
    // 有的编码器不吃 CBR，撞过一次就老实回 VBR，别每次重试都再失败一遍
    private var cbrOk = true
    private var screenW = 1080
    private var screenH = 1920
    /** 电脑端要求的长边像素（0 = 不缩放，用屏幕原生分辨率） */
    private var sidePx = 1920
    // 转屏监听：虚拟显示尺寸必须跟着屏幕朝向走，否则横屏画面会被塞进竖屏画布
    private var displayListener: DisplayManager.DisplayListener? = null
    private var lastRotation = -1
    private var rotateToken = 0

    // 触摸手势暂存
    private var downX = 0f
    private var downY = 0f
    private var moved = false
    /** 拖动轨迹（x0,y0,x1,y1…）：抬手时按真实轨迹补一次 swipe，进度条才跟手 */
    private val movePts = ArrayList<Float>(64)

    // ------------------------------------------------------------ 实时推送
    // 手机收到新短信、相册里多了一张照片，主动推给电脑；电脑端不用再定时轮询。
    private var smsReceiver: android.content.BroadcastReceiver? = null
    private var mediaObserver: android.database.ContentObserver? = null
    private var lastImageId = -1L
    private val seenSms = HashMap<String, Long>()
    private val mediaPushTask = Runnable {
        runCatching { mediaExec.execute { pushNewPhotos() } }
    }

    private fun registerLivePush() {
        if (smsReceiver == null &&
            checkSelfPermission(android.Manifest.permission.RECEIVE_SMS) ==
            android.content.pm.PackageManager.PERMISSION_GRANTED
        ) {
            val r = object : android.content.BroadcastReceiver() {
                override fun onReceive(ctx: Context?, intent: Intent?) {
                    if (intent?.action != android.provider.Telephony.Sms.Intents.SMS_RECEIVED_ACTION) return
                    val parts = android.provider.Telephony.Sms.Intents.getMessagesFromIntent(intent)
                    if (parts.isNullOrEmpty()) return
                    val first = parts[0]
                    val address = first.displayOriginatingAddress
                        ?: first.originatingAddress ?: "未知号码"
                    val body = parts.joinToString("") { it.displayMessageBody ?: "" }
                    if (body.isEmpty()) return
                    val at = first.timestampMillis.takeIf { it > 0 } ?: System.currentTimeMillis()
                    val key = "$address|$at|${body.hashCode()}"
                    synchronized(seenSms) {
                        // 一条长短信会被拆成几段广播，同一条只推一次
                        if (seenSms.containsKey(key)) return
                        seenSms[key] = at
                        if (seenSms.size > 300) {
                            seenSms.entries.minByOrNull { it.value }?.let { seenSms.remove(it.key) }
                        }
                    }
                    sendJsonBg(JSONObject().apply {
                        put("t", "sms-new")
                        put("id", "push-$at")
                        put("address", address)
                        put("body", body)
                        put("date", at)
                        put("read", false)
                    })
                }
            }
            val filter = android.content.IntentFilter(
                android.provider.Telephony.Sms.Intents.SMS_RECEIVED_ACTION
            )
            runCatching {
                if (Build.VERSION.SDK_INT >= 33) {
                    registerReceiver(r, filter, Context.RECEIVER_EXPORTED)
                } else {
                    registerReceiver(r, filter)
                }
                smsReceiver = r
            }.onFailure { Log.w(TAG, "sms receiver not registered", it) }
        }

        if (mediaObserver == null && mediaGranted()) {
            lastImageId = currentMaxImageId()
            val o = object : android.database.ContentObserver(mainHandler) {
                override fun onChange(selfChange: Boolean, uri: Uri?) {
                    // 拍完照系统会连着报好几次，等它安静下来再查
                    mainHandler.removeCallbacks(mediaPushTask)
                    mainHandler.postDelayed(mediaPushTask, 1500)
                }
            }
            runCatching {
                contentResolver.registerContentObserver(
                    MediaStore.Images.Media.EXTERNAL_CONTENT_URI, true, o
                )
                mediaObserver = o
            }.onFailure { Log.w(TAG, "media observer not registered", it) }
        }
    }

    private fun unregisterLivePush() {
        smsReceiver?.let { runCatching { unregisterReceiver(it) } }
        smsReceiver = null
        mediaObserver?.let { runCatching { contentResolver.unregisterContentObserver(it) } }
        mediaObserver = null
        mainHandler.removeCallbacks(mediaPushTask)
    }

    private fun currentMaxImageId(): Long = runCatching {
        contentResolver.query(
            MediaStore.Images.Media.EXTERNAL_CONTENT_URI,
            arrayOf(MediaStore.Images.Media._ID),
            null, null,
            "${MediaStore.Images.Media._ID} DESC"
        )?.use { c -> if (c.moveToFirst()) c.getLong(0) else 0L } ?: 0L
    }.getOrDefault(0L)

    private fun pushNewPhotos() {
        if (!mediaGranted()) return
        val proj = arrayOf(
            MediaStore.Images.Media._ID,
            MediaStore.Images.Media.DISPLAY_NAME,
            MediaStore.Images.Media.SIZE,
            MediaStore.Images.Media.DATE_ADDED,
            MediaStore.Images.Media.MIME_TYPE,
        )
        val fresh = ArrayList<JSONObject>()
        runCatching {
            contentResolver.query(
                MediaStore.Images.Media.EXTERNAL_CONTENT_URI, proj,
                "${MediaStore.Images.Media._ID} > ?", arrayOf(lastImageId.toString()),
                "${MediaStore.Images.Media._ID} ASC"
            )?.use { c ->
                while (c.moveToNext()) {
                    val id = c.getLong(0)
                    if (id <= lastImageId) continue
                    lastImageId = id
                    fresh.add(JSONObject().apply {
                        put("t", "photo-new")
                        put("id", id.toString())
                        put("name", c.getString(1) ?: "IMG_$id")
                        put("size", c.getLong(2))
                        put("date", c.getLong(3) * 1000)
                        put("mime", c.getString(4) ?: "image/jpeg")
                    })
                }
            }
        }.onFailure { Log.w(TAG, "photo push failed", it) }
        for (obj in fresh) sendJsonBg(obj)
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        instance = this
        createChannel()
        measureScreen()
        val p = PhonePrefs.of(this)
        // 上次进程被杀可能把音量留在 0，这里先还原再开新会话
        runCatching {
            val stale = p.castSavedVolume
            if (stale >= 0) {
                val am = getSystemService(Context.AUDIO_SERVICE) as android.media.AudioManager
                am.setStreamVolume(android.media.AudioManager.STREAM_MUSIC, stale, 0)
                p.castSavedVolume = -1
            }
        }
        sidePx = p.sidePx()
        fps = p.fps
        bitrate = p.bitrateMbps * 1_000_000
        codecName = p.codec
        fileReceiver = FileReceiver(this).apply {
            onDone = { name -> CastState.notice("已收到电脑发来的「$name」") }
            onError = { err -> CastState.notice(err) }
        }
        registerLivePush()
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            ACTION_STOP -> {
                teardown(notifyPc = true)
                CastState.update("已停止投屏", "点「扫码连接电脑」可以重新开始")
                stopSelf()
                return START_NOT_STICKY
            }
            ACTION_START_PROJECTION -> {
                val resultCode = intent?.getIntExtra(EXTRA_RESULT_CODE, 0) ?: 0
                @Suppress("DEPRECATION")
                val data: Intent? = intent?.getParcelableExtra(EXTRA_RESULT_DATA)
                if (resultCode != 0 && data != null && isRunning && !closing) {
                    // 电脑端点「投屏」后，手机在系统弹窗里点了允许：
                    // 不复用新连接，直接在现有会话上起编码器，避免 PC 端再握手一次。
                    startProjection(resultCode, data, session.get())
                }
                return START_STICKY
            }
            else -> {
                val host = intent?.getStringExtra(EXTRA_HOST)
                val token = intent?.getStringExtra(EXTRA_TOKEN) ?: ""
                val code = intent?.getStringExtra(EXTRA_CODE) ?: ""
                val pcName = intent?.getStringExtra(EXTRA_PC_NAME) ?: "电脑"
                val port = intent?.getIntExtra(EXTRA_PORT, 8788) ?: 8788
                val resultCode = intent?.getIntExtra(EXTRA_RESULT_CODE, 0) ?: 0
                @Suppress("DEPRECATION")
                val data: Intent? = intent?.getParcelableExtra(EXTRA_RESULT_DATA)
                if (host == null || data == null) {
                    CastState.update("启动参数不完整", "请重新扫码")
                    stopSelf()
                    return START_NOT_STICKY
                }
                // 关键：上一轮服务还没退干净时，新的投屏请求必须重新起一遍，
                // 不能因为 isRunning 为 true 就把新会话丢掉。
                if (isRunning) {
                    Log.i(TAG, "restart requested, closing previous session")
                    teardown(notifyPc = true)
                }
                startForegroundSafely(pcName)
                begin(host, port, token, code, resultCode, data, pcName)
            }
        }
        return START_STICKY
    }

    private fun startForegroundSafely(pcName: String) {
        val notif = buildNotification("正在连接 $pcName…")
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            startForeground(NOTIF_ID, notif, ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION)
        } else {
            startForeground(NOTIF_ID, notif)
        }
    }

    // ------------------------------------------------------------------ 启动
    private fun begin(
        host: String,
        port: Int,
        token: String,
        code: String,
        resultCode: Int,
        data: Intent,
        pcName: String,
    ) {
        val mySession = session.incrementAndGet()
        isRunning = true
        closing = false
        softDisconnected = false
        pendingConfig = null
        reconnects = 0
        videoFrames = 0
        videoBytes = 0
        droppedFrames = 0
        linkBusyUntil = 0
        curHost = host
        curPort = port
        curToken = token
        curCode = code
        curPcName = pcName
        paused = false
        transferring = false
        CastState.paused = false
        CastState.pcName = pcName
        CastState.setLatency(-1)
        acquireWakeLock()
        startRotationWatch(mySession)
        CastState.setPhase(CastState.Phase.CONNECTING)
        CastState.update("正在连接 $pcName…", "$host:$port · 等待电脑响应")
        Thread({ connectAndRun(mySession, resultCode, data, startProjection = true) }, "cast-connect").start()
    }

    private fun buildListener(mySession: Int, connGen: Int) = object : NetClient.Listener {
        private fun stale(): Boolean = connGen != netGen.get()

        override fun onJson(msg: JSONObject) {
            if (stale()) return
            handleMessage(msg)
        }

        override fun onFileFrame(data: ByteArray) {
            if (stale()) return
            fileReceiver?.onFrame(data)
        }

        override fun onPcAudio(data: ByteArray) {
            if (stale()) return
            pcAudio?.feed(data)
        }

        override fun onDisconnected(reason: String) {
            // 旧 socket 的断开回调可能比新连接晚到；不拦住就会把刚重连好的会话拆掉。
            if (stale() || closing || softDisconnected || session.get() != mySession) return
            Log.i(TAG, "disconnected: $reason")
            pcAudio?.stop(); pcAudio = null
            mainHandler.post {
                if (stale() || closing || softDisconnected || session.get() != mySession) return@post
                if (projection != null && reconnects < 2 && PhonePrefs.of(this@CastService).autoReconnect) {
                    // 编码器还在跑，只是链路断了：直接重连，不用重新授权录屏
                    reconnects++
                    audio?.stop()
                    audio = null
                    CastState.setPhase(CastState.Phase.RECONNECTING)
                    CastState.update("连接中断，正在重连…", "$reason · 第 $reconnects 次", true)
                    Thread({
                        Thread.sleep(800)
                        if (!closing && session.get() == mySession) {
                            // 自动重连失败也要保留会话：电脑端可能只是退出了，
                            // 手机端要停在「重新连接」，而不是把服务一起收掉。
                            connectAndRun(
                                mySession,
                                0,
                                null,
                                startProjection = false,
                                keepOnFail = true,
                                connectAttempts = 2,
                                connectTimeoutMs = 2500,
                            )
                        }
                    }, "cast-reconnect").start()
                } else {
                    CastState.update("连接已断开", reason, false)
                    teardown(notifyPc = false)
                    stopSelf()
                }
            }
        }
    }

    private fun connectAndRun(
        mySession: Int,
        resultCode: Int,
        data: Intent?,
        startProjection: Boolean,
        keepOnFail: Boolean = false,
        connectAttempts: Int = 3,
        connectTimeoutMs: Int = 5000,
    ) {
        // 每次连接都换一代；旧 socket 的 onDisconnected/onJson 不会再影响新会话。
        val connGen = netGen.incrementAndGet()
        val client = NetClient(buildListener(mySession, connGen))
        var ok = false
        for (attempt in 1..connectAttempts) {
            if (closing || session.get() != mySession || connGen != netGen.get()) return
            if (client.connect(curHost, curPort, connectTimeoutMs)) {
                ok = true
                break
            }
            CastState.update("正在连接 $curPcName…", "第 $attempt 次没连上，正在重试", true)
            try {
                Thread.sleep(700)
            } catch (e: InterruptedException) {
                return
            }
        }
        if (!ok) {
            if (keepOnFail) {
                // 这是用户点「重连」失败的：别把录屏授权和配对信息一起收掉，
                // 留在断开的界面上，用户可以再点一次重连。
                softDisconnected = true
                reconnectSeq.incrementAndGet()
                CastState.setPhase(CastState.Phase.OFFLINE)
                CastState.update("重连失败", "电脑端「无线配对」页还开着吗？配对信息已保留，可再点「重连」", false)
                updateNotification("重连失败 · 配对信息已保留，可再试")
                return
            }
            CastState.update("连不上电脑", "确认手机和电脑在同一个 Wi-Fi，电脑端「无线配对」页要开着")
            notify("连不上电脑 $curHost:$curPort")
            mainHandler.post {
                if (session.get() == mySession) {
                    teardown(notifyPc = false)
                    stopSelf()
                }
            }
            return
        }
        if (closing || session.get() != mySession || connGen != netGen.get()) {
            client.close()
            return
        }
        net = client
        softDisconnected = false
        // 已经连上电脑了，把攒着的手机通知补发过去，之后来一条推一条
        NotificationBridge.attach { sendJsonBg(it) }
        client.sendJson(JSONObject().apply {
            put("t", "hello")
            put("token", curToken)
            put("code", curCode)
            put("name", Build.MODEL)
            put("model", Build.MODEL)
            put("android", Build.VERSION.RELEASE)
            put("ver", BuildConfig.VERSION_NAME)
            // 电脑端据此判断能不能开「手机作为扬声器」/「在手机上播放」
            put("cap", "pc-audio,phone-audio")
            put("w", outW)
            put("h", outH)
            put("codec", codecName)
        })
        updateNotification("已连接 $curPcName")
        startHeartbeat(mySession)
        startStats(mySession)
        if (!startProjection) {
            // 网络临时断开后的重连：告诉 PC 是恢复，不是新开一次授权。
            sendJsonBg(JSONObject().put("t", "reconnect"))
        }
        if (startProjection && data != null) {
            mainHandler.post {
                if (session.get() == mySession) startProjection(resultCode, data, mySession)
            }
        } else {
            // 重连：录屏授权和配对信息还在。断开期间编码器可能被系统收走，
            // 或输出缓冲已经停住；直接重建编码器，别赌“旧编码器还能继续吐帧”。
            mainHandler.post {
                if (closing || session.get() != mySession) return@post
                stopVideo()
                if (!startVideo()) {
                    softDisconnected = true
                    reconnectSeq.incrementAndGet()
                    net?.close()
                    net = null
                    CastState.update("重连失败", "画面编码器没有启动起来，配对信息已保留，可再点「重连」", false)
                    updateNotification("重连失败 · 可再试")
                    return@post
                }
                if (audio == null) startAudio()
                sendJsonBg(JSONObject().apply {
                    put("t", "start")
                    put("w", outW)
                    put("h", outH)
                    put("codec", codecName)
                })
                updateNotification("正在投屏 $outW×$outH · ${codecName.uppercase()}")
                CastState.setPhase(CastState.Phase.ONLINE)
                CastState.update("已重新连上 $curPcName", "画面已接续 · $outW×$outH · ${codecName.uppercase()}", true)
            }
        }
    }

    private fun startHeartbeat(mySession: Int) {
        heartbeat?.let { return }
        heartbeat = Thread({
            while (!closing && session.get() == mySession) {
                // 带上时间戳：电脑端原样回一个 pong，就能算出这一段链路的往返时延
                pingSentAt = System.currentTimeMillis()
                runCatching {
                    net?.sendJson(JSONObject().put("t", "ping").put("ts", pingSentAt))
                }
                try {
                    Thread.sleep(4000)
                } catch (e: InterruptedException) {
                    return@Thread
                }
            }
        }, "cast-heartbeat").apply { isDaemon = true; start() }
    }

    /** 每 500ms 推一次播放状态（换视频要尽快让电脑清旧音频），帧率仍按 1 秒统计。 */
    private fun startStats(mySession: Int) {
        Thread({
            var last = 0L
            var lastStat = System.currentTimeMillis()
            while (!closing && !softDisconnected && session.get() == mySession) {
                try {
                    Thread.sleep(500)
                } catch (e: InterruptedException) {
                    return@Thread
                }
                if (closing || session.get() != mySession) return@Thread
                val total = videoFrames
                // 手机端播放进度：电脑端据此画进度条、支持拖动跳转；
                // 刷短视频时也用它判断"换了一条"，及时丢掉上一段音频。
                runCatching {
                    val snap = MediaBridge.inspect(this)
                    net?.sendJson(JSONObject().apply {
                        put("t", "media")
                        put("ok", snap.has)
                        put("playing", snap.playing)
                        put("pos", snap.pos)
                        put("dur", snap.dur)
                        put("title", snap.title)
                        put("artist", snap.artist)
                        put("app", snap.app)
                        put("pkg", snap.pkg)
                        put("volume", snap.volume)
                        put("muted", snap.muted)
                    })
                }
                val now = System.currentTimeMillis()
                if (now - lastStat < 1000) continue
                val elapsed = (now - lastStat) / 1000.0
                val delta = ((total - last) / elapsed).toInt()
                last = total
                lastStat = now
                val mb = videoBytes / (1024 * 1024)
                mainHandler.post {
                    if (closing || softDisconnected || session.get() != mySession) return@post
                    CastState.metrics(delta, outW, outH, paused)
                    if (paused) {
                        // 暂停时不改写状态文案，恢复时再回到"正在投屏"
                    } else if (total == 0L) {
                        CastState.update("已连上电脑，但编码器没有出画面", "稍等几秒；一直 0 帧说明这台手机的录屏编码被系统拦了", true)
                    } else {
                        CastState.update(
                            "正在投屏 · $delta fps",
                            "$outW×$outH · 已发送 $total 帧 · $mb MB",
                            true
                        )
                    }
                }
            }
        }, "cast-stats").apply { isDaemon = true; start() }
    }

    /** 电脑端点「投屏」：已授权就直接起编码器，没授权就在手机通知栏要一次录屏权限。 */
    private fun handlePcProjectRequest() {
        if (closing || softDisconnected) return
        if (encoder != null || preparing) return
        if (projection != null) {
            beginVideoAfterConfig()
            return
        }
        showProjectionRequestNotification()
    }

    private fun startProjection(resultCode: Int, data: Intent, mySession: Int) {        val mgr = getSystemService(Context.MEDIA_PROJECTION_SERVICE) as MediaProjectionManager
        val proj = try {
            mgr.getMediaProjection(resultCode, data)
        } catch (e: Exception) {
            Log.w(TAG, "getMediaProjection failed", e)
            failToPc("拿不到录屏授权（${e.javaClass.simpleName}）：请重新扫码，并在系统弹窗里点“立即开始”")
            return
        }
        if (proj == null) {
            failToPc("拿不到录屏授权：系统返回了空授权，请重新扫码")
            return
        }
        projection = proj
        proj.registerCallback(object : MediaProjection.Callback() {
            override fun onStop() {
                Log.i(TAG, "projection stopped by system")
                // 上一轮会话被我们主动 stop 时也会回调，别让它把新会话带走
                if (session.get() != mySession) return
                CastState.update("投屏已结束", "系统收回了录屏权限")
                teardown(notifyPc = true)
                stopSelf()
            }
        }, mainHandler)

        // 电脑端在 hello 之后会立刻下发清晰度配置。先等一小会儿再起编码器：
        // 之前先用旧尺寸起一次、收到 config 再停掉重建，用户看到的就是
        // "刚连上画面卡住一两秒，然后才正常"。
        // 音频不依赖视频编码器，先起采音：否则要等 startVideo() 建完编码器
        // 才开始采，刚投上屏的短视频前一两秒就是没声的。
        startAudio()
        preparing = true
        mainHandler.postDelayed({ beginVideoAfterConfig() }, 350)
    }

    private fun beginVideoAfterConfig() {
        if (closing || projection == null) {
            preparing = false
            return
        }
        preparing = false
        pendingConfig?.let { cfg ->
            pendingConfig = null
            applyConfigValues(cfg)
        }
        if (!startVideo()) {
            audio?.stop()
            audio = null
            CastState.setPhase(CastState.Phase.OFFLINE)
            return
        }
        if (audio == null) startAudio()
        sendJsonBg(JSONObject().apply {
            put("t", "start")
            put("w", outW)
            put("h", outH)
            put("codec", codecName)
        })
        updateNotification("正在投屏 $outW×$outH · ${codecName.uppercase()}")
        CastState.setPhase(CastState.Phase.ONLINE)
        CastState.update("正在投屏", "$outW×$outH · ${codecName.uppercase()} · ${fps}fps")
    }

    // ------------------------------------------------------------------ 视频
    private fun startVideo(): Boolean {
        // 机型不一定有 HEVC / AV1 硬件编码器，按优先级逐个试，失败就退回 H.264
        val candidates = when (codecName) {
            "h265" -> listOf("h265" to MediaFormat.MIMETYPE_VIDEO_HEVC, "h264" to MediaFormat.MIMETYPE_VIDEO_AVC)
            "av1" -> listOf("av1" to MediaFormat.MIMETYPE_VIDEO_AV1, "h264" to MediaFormat.MIMETYPE_VIDEO_AVC)
            else -> listOf("h264" to MediaFormat.MIMETYPE_VIDEO_AVC)
        }
        val reasons = StringBuilder()
        for ((name, mime) in candidates) {
            // 和 NectarLink 一样只试必要的组合：先带 SPS/PPS 前缀，个别编码器
            // 不接受就退回不带；再按用户选的 HDR，失败退回 SDR。固定帧率后
            // 不再为 VFR 反复重建编码器。
            val tries = if (hdr) {
                listOf(true to true, false to true, true to false, false to false)
            } else {
                listOf(true to false, false to false)
            }
            for ((prepend, useHdr) in tries) {
                try {
                    encodeWith(name, mime, prepend, useHdr)
                    if (name != codecName) {
                        Log.w(TAG, "编码器回退为 $name")
                        notify("这台手机不支持所选编码，已回退为 ${name.uppercase()}")
                    }
                    if (hdr && !useHdr) notify("这台手机的编码器不支持 HDR，已按普通画面推流")
                    return true
                } catch (e: Exception) {
                    Log.w(TAG, "startVideo $name hdr=$useHdr prepend=$prepend failed", e)
                    reasons.append("${name.uppercase()}(${e.javaClass.simpleName}) ")
                    // 编码器不吃 CBR 时别在每次重试里再撞一次，直接退回 VBR
                    cbrOk = false
                    stopVideo()
                    // 硬件编码器释放要一点时间；立刻重配经常还会报 CodecException
                    runCatching { Thread.sleep(180) }
                }
            }
        }
        if (sidePx >= 3840 && !upscaleFallbackTried) {
            // 少数机型的编码器只支持 3840×2160 横屏，竖屏 4K 直接 configure 失败。
            // 明确提示后再降一次，别让用户对着“4K”看黑屏，也别悄悄假装成功。
            upscaleFallbackTried = true
            sidePx = 2160
            recomputeOutSize()
            notify("这台手机的编码器不支持真 4K，已临时降到 2K；换 USB 或 5GHz Wi-Fi 再试")
            Log.w(TAG, "4K encoder unsupported, fallback to ${outW}x${outH}")
            return startVideo()
        }
        if (sidePx >= 1920 && !hdFallbackTried) {
            // 1080p 硬件编码器被别的 App 占着时，先用 720p 把画面接上，
            // 别让用户对着“编码器启动失败”直接断开。
            hdFallbackTried = true
            sidePx = 1280
            recomputeOutSize()
            notify("1080p 编码器启动失败，已临时降到 720p 重试")
            Log.w(TAG, "1080p encoder unsupported, fallback to ${outW}x${outH}")
            return startVideo()
        }
        val detail = "编码器启动失败：${reasons.toString().trim()}"
        CastState.update("无法启动编码", detail)
        notify(detail)
        failToPc(detail)
        return false
    }

    /** 失败原因先发给电脑再收摊 —— 否则用户只能看到一个"连不上"，什么信息都没有。 */
    private fun failToPc(text: String) {
        Log.w(TAG, "fail: $text")
        val payload = JSONObject().apply {
            put("t", "info")
            put("level", "error")
            put("text", text)
        }
        // 这句必须真的送到，才允许收摊，所以最多等 800ms
        runCatching {
            ioExec.submit { runCatching { net?.sendJson(payload) } }
                .get(800, java.util.concurrent.TimeUnit.MILLISECONDS)
        }
        CastState.update("投屏失败", text, false)
        mainHandler.postDelayed({
            teardown(notifyPc = false)
            stopSelf()
        }, 400)
    }

    /**
     * 默认走硬编；用户在设置里关掉"硬件编解码"时，优先挑系统里的软件编码器。
     * 少数机型（尤其老麒麟）硬编一开就花屏，软编虽然吃 CPU 但画面稳。
     */
    private fun createEncoder(mime: String): MediaCodec {
        if (PhonePrefs.of(this).hardwareCodec) return MediaCodec.createEncoderByType(mime)
        runCatching {
            for (info in android.media.MediaCodecList(android.media.MediaCodecList.REGULAR_CODECS).codecInfos) {
                if (!info.isEncoder || !info.isSoftwareOnly) continue
                if (!info.supportedTypes.any { it.equals(mime, ignoreCase = true) }) continue
                return MediaCodec.createByCodecName(info.name)
            }
        }
        notify("这台手机没有可用的软件编码器，仍用硬件编码")
        return MediaCodec.createEncoderByType(mime)
    }

    private fun encodeWith(name: String, mime: String, prepend: Boolean, useHdr: Boolean) {
        val proj = projection ?: throw IllegalStateException("没有录屏授权")
        val format = MediaFormat.createVideoFormat(mime, outW, outH).apply {
            setInteger(MediaFormat.KEY_COLOR_FORMAT, MediaCodecInfo.CodecCapabilities.COLOR_FormatSurface)
            setInteger(MediaFormat.KEY_BIT_RATE, bitrate)
            // 照 NectarLink 的编码参数：固定帧率，不跑 VFR。
            // VFR 在 24 帧片源上只出 24 帧，静止时又靠补帧，节奏忽快忽慢；
            // 固定 30/60 帧输出，电脑端收到的节奏才是稳定的。
            setInteger(MediaFormat.KEY_FRAME_RATE, fps.coerceIn(15, 60))
            // 关键帧 10 秒一个。关键帧越大越容易在 TCP 上顶出一个尖峰，
            // 原来 2 秒一个，追剧时每两秒就有一次可感知的顿挫。
            setInteger(MediaFormat.KEY_I_FRAME_INTERVAL, 10)
            // 静止画面每 100ms 补一帧，和参考项目一致；太稀会让电脑端误判卡死。
            runCatching {
                setInteger(MediaFormat.KEY_REPEAT_PREVIOUS_FRAME_AFTER, 100_000)
            }
            // 实时编码：不重排、不攒 B 帧，解出来就是当前画面。
            setInteger(MediaFormat.KEY_PRIORITY, 0)
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                runCatching { setInteger(MediaFormat.KEY_MAX_B_FRAMES, 0) }
            }
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                runCatching { setInteger(MediaFormat.KEY_LATENCY, 1) }
            }
            // 电脑端按 BT.709 / limited 转 RGB，颜色不会发灰或过曝。
            setInteger(MediaFormat.KEY_COLOR_STANDARD, MediaFormat.COLOR_STANDARD_BT709)
            setInteger(MediaFormat.KEY_COLOR_RANGE, MediaFormat.COLOR_RANGE_LIMITED)
            setInteger(MediaFormat.KEY_COLOR_TRANSFER, MediaFormat.COLOR_TRANSFER_SDR_VIDEO)
            // 码率控制用 CBR：VBR 遇到画面突变（追剧的打斗、镜头切换）会甩出尖峰，
            // 瞬时顶到平均码率的三四倍，链路上其他包一起排队，看着就是"轻微不流畅"。
            // 编码器不吃 CBR 时退回 VBR，并且记住别再试（cbrOk）。
            if (cbrOk) {
                runCatching {
                    setInteger(
                        MediaFormat.KEY_BITRATE_MODE,
                        MediaCodecInfo.EncoderCapabilities.BITRATE_MODE_CBR
                    )
                }.onFailure {
                    cbrOk = false
                    setInteger(
                        MediaFormat.KEY_BITRATE_MODE,
                        MediaCodecInfo.EncoderCapabilities.BITRATE_MODE_VBR
                    )
                }
            } else {
                setInteger(
                    MediaFormat.KEY_BITRATE_MODE,
                    MediaCodecInfo.EncoderCapabilities.BITRATE_MODE_VBR
                )
            }
            if (denoiseLevel != "off") {
                // 低码率时限制 QP 上限，编码器不会为了省流量把画面压成一块块马赛克
                runCatching {
                    setInteger(
                        MediaFormat.KEY_VIDEO_QP_MAX,
                        if (denoiseLevel == "strong") 38 else 44
                    )
                }
            }
            if (useHdr && mime == MediaFormat.MIMETYPE_VIDEO_HEVC) {
                // HDR 直通：HEVC Main10，让电脑端按 10bit 解码再做 HDR→SDR 映射
                runCatching {
                    setInteger(
                        MediaFormat.KEY_PROFILE,
                        MediaCodecInfo.CodecProfileLevel.HEVCProfileMain10
                    )
                }
            }
            if (prepend) {
                // 每个关键帧带 SPS/PPS：电脑端中途重连或重启解码器也能马上出画面
                setInteger(MediaFormat.KEY_PREPEND_HEADER_TO_SYNC_FRAMES, 1)
            }
        }
        // 注意：configure 失败后同一个 codec 实例不能复用，必须重新 create
        val codec = createEncoder(mime)
        val sizeOk = runCatching {
            codec.codecInfo.getCapabilitiesForType(mime)
                .videoCapabilities.isSizeSupported(outW, outH)
        }.getOrDefault(true)
        if (!sizeOk) {
            runCatching { codec.release() }
            throw IllegalArgumentException("编码器不支持 ${outW}x${outH}")
        }
        try {
            codec.configure(format, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE)
            val surface = codec.createInputSurface()
            inputSurface = surface
            codec.start()
            encoder = codec
            val vd = proj.createVirtualDisplay(
                "yingchuang",
                outW,
                outH,
                resources.displayMetrics.densityDpi,
                DisplayManager.VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR,
                surface,
                null,
                null
            )
            if (vd == null) throw IllegalStateException("createVirtualDisplay 返回空")
            virtualDisplay = vd
            codecName = name
            pumping.set(true)
            dropUntilKeyframe = false
            videoQueue.clear()
            // 发送和编码分开：编码线程只管出帧，发送线程慢的时候由 4 帧小队列丢帧，
            // 不会把 MediaCodec 的输出缓冲堵住（堵住就是整条投屏卡死）。
            videoSender = Thread({ sendLoop() }, "video-send").apply { isDaemon = true; start() }
            drainThread = Thread({ drainLoop(codec) }, "video-drain").apply { isDaemon = true; start() }
        } catch (e: Exception) {
            runCatching { codec.stop() }
            runCatching { codec.release() }
            throw e
        }
    }

    private fun drainLoop(codec: MediaCodec) {
        val info = MediaCodec.BufferInfo()
        val gen = session.get()
        while (pumping.get()) {
            // 会话已经换了就别再往里塞旧编码器的数据
            if (session.get() != gen) break
            try {
                val index = codec.dequeueOutputBuffer(info, 10_000)
                if (index >= 0) {
                    if (info.size > 0) {
                        val buf = codec.getOutputBuffer(index)
                        if (buf != null) {
                            val bytes = ByteArray(info.size)
                            buf.position(info.offset)
                            buf.get(bytes, 0, info.size)
                            val keyframe = (info.flags and MediaCodec.BUFFER_FLAG_KEY_FRAME) != 0
                            // 暂停、传文件、链路恢复期：这一帧直接丢，但仍要走 releaseOutputBuffer，
                            // 否则编码器的输出缓冲会被占满、整条流水线一起卡死。
                            if (softDisconnected) {
                                // 用户主动断开：编码器先留着，帧全部丢掉，重连时再要关键帧。
                                droppedFrames++
                                dropUntilKeyframe = true
                            } else if (paused || transferring || SystemClock.elapsedRealtime() < linkBusyUntil) {
                                droppedFrames++
                                dropUntilKeyframe = true
                                requestSyncFrame(codec)
                            } else {
                                enqueueVideo(VideoFrame(bytes, keyframe), codec)
                            }
                        }
                    }
                    codec.releaseOutputBuffer(index, false)
                }
            } catch (e: IllegalStateException) {
                Log.w(TAG, "encoder stopped", e)
                break
            } catch (e: Exception) {
                Log.w(TAG, "drain error", e)
                break
            }
        }
    }

    /**
     * 参考 NectarLink 的 4 帧队列：网络跟不上时丢帧并要一个新关键帧，
     * 而不是让旧帧排队。排队才是“越来越延迟、最后卡住”的根因。
     */
    private fun enqueueVideo(frame: VideoFrame, codec: MediaCodec) {
        if (dropUntilKeyframe && !frame.keyframe) {
            droppedFrames++
            return
        }
        if (videoQueue.offer(frame)) {
            if (frame.keyframe) dropUntilKeyframe = false
            return
        }
        // 队列满了。关键帧就把旧的全清掉直接换新；普通帧就丢到下一个关键帧为止。
        if (frame.keyframe) {
            videoQueue.clear()
            videoQueue.offer(frame)
            dropUntilKeyframe = false
        } else {
            droppedFrames++
            dropUntilKeyframe = true
            requestSyncFrame(codec)
        }
    }

    private fun requestSyncFrame(codec: MediaCodec?) {
        if (codec == null) return
        runCatching {
            codec.setParameters(
                android.os.Bundle().apply {
                    putInt(MediaCodec.PARAMETER_KEY_REQUEST_SYNC_FRAME, 0)
                }
            )
        }
    }

    private fun sendLoop() {
        while (pumping.get() || videoQueue.isNotEmpty()) {
            val frame = runCatching {
                videoQueue.poll(100, java.util.concurrent.TimeUnit.MILLISECONDS)
            }.getOrNull() ?: continue
            if (!pumping.get()) break
            if (softDisconnected || paused || transferring || SystemClock.elapsedRealtime() < linkBusyUntil) {
                droppedFrames++
                continue
            }
            val t0 = SystemClock.elapsedRealtime()
            net?.sendVideo(frame.data, 0, frame.data.size)
            val cost = SystemClock.elapsedRealtime() - t0
            if (cost > 250) {
                // 一次写卡了 250ms 以上，基本就是发送缓冲满了：先丢半秒，
                // 让心跳、拖动指令先走，别让它们排在视频包后面。
                linkBusyUntil = SystemClock.elapsedRealtime() + 500
                dropUntilKeyframe = true
                requestSyncFrame(encoder)
                Log.w(TAG, "link congested, dropping frames for 500ms (write=$cost ms)")
            }
            videoFrames++
            videoBytes += frame.data.size.toLong()
        }
    }

    private fun stopVideo() {
        pumping.set(false)
        videoQueue.clear()
        videoSender?.interrupt()
        videoSender?.join(600)
        videoSender = null
        drainThread?.join(600)
        drainThread = null
        // 先停编码器，再拆 Surface，最后放 VirtualDisplay。
        // 反过来先放 Display 会把编码器的输出 Surface 一起抽走，下一次 configure
        // 容易直接抛 CodecException（转屏、改清晰度时最常见）。
        runCatching { encoder?.stop() }
        runCatching { encoder?.release() }
        encoder = null
        runCatching { inputSurface?.release() }
        inputSurface = null
        runCatching { virtualDisplay?.release() }
        virtualDisplay = null
    }

    // ------------------------------------------------------------------ 音频
    private fun startAudio() {
        // 「在手机上播放」或电脑声音回传时，手机这一路不送电脑，重连/切回来也别偷偷采
        if (phoneLocalAudio || pcAudio != null) {
            audio?.stop(); audio = null
            return
        }
        val proj = projection ?: return
        val client = net ?: return
        // 刚投上屏时这里已经起过一次；beginVideoAfterConfig 再调时不要
        // 把正在采的音轨停掉重来，否则会再抖出一小段无声。
        if (audio != null) return
        if (!phoneLocalAudio) mutePhoneForCast()
        audio?.stop()
        val cap = AudioCapture(client, { proj }, { audioAllowed() })
        audio = if (cap.start()) cap else null
    }

    /**
     * 采集点在系统音量之前（AudioPlaybackCapture 抓的是 app 播放流），
     * 所以手机这一路静音不会影响送到电脑的声音，不用再做"静音就不发"的判断。
     */
    private fun audioAllowed(): Boolean = true

    // ------------------------------------------------------ 电脑声音 / 手机本地
    private fun setPcAudio(on: Boolean) {
        if (on) {
            if (pcAudio == null) pcAudio = PcAudioPlayer()
            // 电脑声音要能从手机出来，先把投屏时的静音恢复；同时停掉手机→电脑采集，
            // 否则同一份手机声音会在电脑和手机各放一遍。
            restorePhoneVolume(audible = true)
            audio?.stop()
            audio = null
        } else {
            pcAudio?.stop()
            pcAudio = null
            if (!phoneLocalAudio) startAudio()
        }
    }

    private fun setPhoneLocalAudio(on: Boolean) {
        phoneLocalAudio = on
        if (on) {
            restorePhoneVolume()
            audio?.stop()
            audio = null
        } else if (pcAudio == null) {
            startAudio()
        }
    }

    // -------------------------------------------------------------- 手机静音
    private var savedMusicVolume = -1
    private var phoneMuted = false

    /** 投屏期间把手机媒体音量压到 0；断开时还原成投屏前的值。 */
    private fun mutePhoneForCast() {
        val p = PhonePrefs.of(this)
        if (!p.mutePhoneOnCast) return
        runCatching {
            val am = getSystemService(Context.AUDIO_SERVICE) as android.media.AudioManager
            if (savedMusicVolume < 0) {
                val cur = am.getStreamVolume(android.media.AudioManager.STREAM_MUSIC)
                savedMusicVolume = cur
                p.castSavedVolume = cur
            }
            // 当扬声器时曾把音量抬起来过；关掉后要重新压回 0，不能因为已有 saved 就跳过
            am.setStreamVolume(android.media.AudioManager.STREAM_MUSIC, 0, 0)
            phoneMuted = true
        }
    }

    private fun restorePhoneVolume(audible: Boolean = false) {
        val p = PhonePrefs.of(this)
        var target = if (savedMusicVolume >= 0) savedMusicVolume else p.castSavedVolume
        if (audible && target <= 0) {
            // 投屏时本来就把它压到 0 了；当扬声器用却还是 0，用户会以为没生效
            runCatching {
                val am = getSystemService(Context.AUDIO_SERVICE) as android.media.AudioManager
                target = am.getStreamMaxVolume(android.media.AudioManager.STREAM_MUSIC) / 2
            }
        }
        if (target >= 0) {
            runCatching {
                val am = getSystemService(Context.AUDIO_SERVICE) as android.media.AudioManager
                am.setStreamVolume(android.media.AudioManager.STREAM_MUSIC, target, 0)
            }
        }
        // audible=true 只是临时抬起来给「手机作为扬声器」用，原始音量还得留着，
        // 等关掉扬声器/断开时再还回去。
        if (!audible) {
            savedMusicVolume = -1
            phoneMuted = false
            runCatching { p.castSavedVolume = -1 }
        }
    }

    // ------------------------------------------------------------ 短信 / 相册
    private fun smsGranted(): Boolean =
        checkSelfPermission(android.Manifest.permission.READ_SMS) ==
            android.content.pm.PackageManager.PERMISSION_GRANTED

    private fun mediaGranted(): Boolean {
        val perm =
            if (android.os.Build.VERSION.SDK_INT >= 33) android.Manifest.permission.READ_MEDIA_IMAGES
            else android.Manifest.permission.READ_EXTERNAL_STORAGE
        return checkSelfPermission(perm) == android.content.pm.PackageManager.PERMISSION_GRANTED
    }

    private fun sendSmsList(rid: Int, limit: Int) {
        val out = JSONObject().put("t", "sms-list").put("rid", rid)
        if (!smsGranted()) {
            sendJsonBg(out.put("err", "no-sms-permission"))
            return
        }
        val items = org.json.JSONArray()
        try {
            contentResolver.query(
                android.net.Uri.parse("content://sms/inbox"),
                arrayOf("_id", "address", "body", "date", "read"),
                null, null, "date DESC"
            )?.use { c ->
                var n = 0
                while (c.moveToNext() && n < limit) {
                    items.put(JSONObject().apply {
                        put("id", c.getString(0) ?: "")
                        put("address", c.getString(1) ?: "")
                        put("body", c.getString(2) ?: "")
                        put("date", c.getLong(3))
                        put("read", c.getInt(4) == 1)
                    })
                    n++
                }
            }
        } catch (e: Exception) {
            Log.w(TAG, "sms query failed", e)
            sendJsonBg(out.put("err", "read-failed"))
            return
        }
        sendJsonBg(out.put("items", items))
    }

    private fun sendPhotoList(rid: Int, limit: Int) {
        val out = JSONObject().put("t", "photo-list").put("rid", rid)
        if (!mediaGranted()) {
            sendJsonBg(out.put("err", "no-media-permission"))
            return
        }
        val items = org.json.JSONArray()
        try {
            contentResolver.query(
                android.provider.MediaStore.Images.Media.EXTERNAL_CONTENT_URI,
                arrayOf("_id", "_display_name", "_size", "date_modified", "mime_type"),
                null, null, "date_modified DESC"
            )?.use { c ->
                var n = 0
                while (c.moveToNext() && n < limit) {
                    items.put(JSONObject().apply {
                        put("id", c.getString(0) ?: "")
                        put("name", c.getString(1) ?: "IMG")
                        put("size", c.getLong(2))
                        put("date", c.getLong(3) * 1000L)
                        put("mime", c.getString(4) ?: "image/jpeg")
                    })
                    n++
                }
            }
        } catch (e: Exception) {
            Log.w(TAG, "photo query failed", e)
            sendJsonBg(out.put("err", "read-failed"))
            return
        }
        sendJsonBg(out.put("items", items))
    }

    private fun sendPhotoBytes(rid: Int, pid: String, name: String) {
        val client = net
        val out = JSONObject().put("t", "photo-end").put("rid", rid)
        if (client == null) return
        if (!mediaGranted()) {
            sendJsonBg(JSONObject().put("t", "photo-end").put("rid", rid).put("err", "no-media-permission"))
            return
        }
        val idNum = pid.toLongOrNull()
        if (idNum == null) {
            sendJsonBg(out.put("err", "not-found"))
            return
        }
        val uri = android.content.ContentUris.withAppendedId(
            android.provider.MediaStore.Images.Media.EXTERNAL_CONTENT_URI, idNum
        )
        var total = -1L
        runCatching {
            contentResolver.openAssetFileDescriptor(uri, "r")?.use { total = it.length }
        }
        val buf = ByteArray(64 * 1024)
        try {
            val input = contentResolver.openInputStream(uri)
            if (input == null) {
                sendJsonBg(out.put("err", "not-found"))
                return
            }
            input.use { stream ->
                client.sendJson(
                    JSONObject().put("t", "photo-head").put("rid", rid)
                        .put("size", total).put("name", name)
                )
                val tag = ByteArray(4)
                tag[0] = ((rid ushr 24) and 0xFF).toByte()
                tag[1] = ((rid ushr 16) and 0xFF).toByte()
                tag[2] = ((rid ushr 8) and 0xFF).toByte()
                tag[3] = (rid and 0xFF).toByte()
                while (true) {
                    val n = stream.read(buf)
                    if (n <= 0) break
                    val frame = ByteArray(4 + n)
                    System.arraycopy(tag, 0, frame, 0, 4)
                    System.arraycopy(buf, 0, frame, 4, n)
                    client.sendImage(frame, 0, frame.size)
                }
            }
        } catch (e: Exception) {
            Log.w(TAG, "photo read failed", e)
            sendJsonBg(out.put("err", "read-failed"))
            return
        }
        sendJsonBg(out)
    }

    private fun deletePhotos(rid: Int, ids: List<Long>) {
        val act = MainActivity.current
        if (act == null || !MainActivity.foreground) {
            sendJsonBg(JSONObject().put("t", "photo-delete").put("rid", rid).put("err", "app-not-open"))
            return
        }
        act.runOnUiThread {
            act.requestDeletePhotos(ids) { deleted, err ->
                val out = JSONObject().put("t", "photo-delete").put("rid", rid).put("deleted", deleted)
                if (err.isNotBlank()) out.put("err", err)
                sendJsonBg(out)
            }
        }
    }

    // ------------------------------------------------------------------ 消息
    private fun handleMessage(msg: JSONObject) {
        when (msg.optString("t")) {
            "config" -> {
                if (projection == null || preparing) {
                    // 编码器还没起来，先记下，等 beginVideoAfterConfig 里一次用对
                    pendingConfig = msg
                } else {
                    applyConfigFrom(msg)
                }
            }
            "touch" -> handleTouch(
                msg.optString("a"),
                msg.optDouble("x", 0.5).toFloat(),
                msg.optDouble("y", 0.5).toFloat()
            )
            "notif-dismiss" -> NotificationBridge.dismiss(msg.optString("key"))
            "notif-dismiss-all" -> NotificationBridge.dismissAll()
            "cinema" -> {
                val newVfr = msg.optBoolean("vfr", vfr)
                val newHdr = msg.optBoolean("hdr", hdr)
                val newDenoise = msg.optString("denoise", denoiseLevel)
                val changed = newVfr != vfr || newHdr != hdr || newDenoise != denoiseLevel
                vfr = newVfr
                hdr = newHdr
                denoiseLevel = newDenoise
                // 这些开关只影响编码器参数，编码器在跑就重建一次（编码器不在跑则下次自然生效）
                if (changed && projection != null && encoder != null) {
                    mainHandler.postDelayed({
                        if (projection == null || closing || encoder == null) return@postDelayed
                        stopVideo()
                        if (startVideo()) {
                            sendJsonBg(JSONObject().apply {
                                put("t", "start")
                                put("w", outW)
                                put("h", outH)
                                put("codec", codecName)
                            })
                        }
                    }, 300)
                }
            }
            "project" -> mainHandler.post { handlePcProjectRequest() }
            "keyframe" -> requestSyncFrame(encoder)
            "reboot-encoder" -> {
                // 电脑端发现画面停了（心跳还在、视频帧不来），让这边重开一次编码器。
                // 切 4K、播放器抢解码器、HDR 切换之后编码器卡死，重开一次基本都能接上。
                mainHandler.postDelayed({
                    if (closing || projection == null || encoder == null) return@postDelayed
                    Log.w(TAG, "pc asked to restart encoder")
                    stopVideo()
                    if (startVideo()) {
                        sendJsonBg(JSONObject().apply {
                            put("t", "start")
                            put("w", outW)
                            put("h", outH)
                            put("codec", codecName)
                        })
                        CastState.update("画面刚刚卡住了", "已自动重启编码，正在恢复…", true)
                    } else {
                        CastState.update("画面卡住了，重启编码失败", "点「停止投屏」后重新扫码", false)
                    }
                }, 250)
            }
            "phone" -> handlePhone(msg)
            "media_cmd" -> {
                val act = msg.optString("act")
                val ratio = msg.optDouble("ratio", 0.0).toFloat()
                val sec = msg.optInt("sec", if (act == "volume") msg.optInt("level", 50) else 10)
                val ok = MediaBridge.command(this, act, ratio, sec)
                if (!ok && act != "volume" && act != "mute_toggle") {
                    sendJsonBg(JSONObject().apply {
                        put("t", "info")
                        put("level", "warn")
                        put("text", "手机端没有读到正在播放的视频（请在系统设置里给MirrorDeck开启「通知使用权」）")
                    })
                }
            }
            "sms-list" -> {
                val rid = msg.optInt("rid", 0)
                val limit = msg.optInt("limit", 300).coerceIn(1, 2000)
                mediaExec.execute { sendSmsList(rid, limit) }
            }
            "photo-list" -> {
                val rid = msg.optInt("rid", 0)
                val limit = msg.optInt("limit", 60).coerceIn(1, 1000)
                mediaExec.execute { sendPhotoList(rid, limit) }
            }
            "photo-get" -> {
                val rid = msg.optInt("rid", 0)
                val pid = msg.optString("id")
                val name = msg.optString("name")
                mediaExec.execute { sendPhotoBytes(rid, pid, name) }
            }
            "photo-delete" -> {
                val rid = msg.optInt("rid", 0)
                val arr = msg.optJSONArray("ids")
                val ids = ArrayList<Long>()
                if (arr != null) {
                    for (i in 0 until arr.length()) {
                        val id = arr.optLong(i, 0L)
                        if (id > 0L) ids.add(id)
                    }
                }
                mediaExec.execute { deletePhotos(rid, ids) }
            }
            "key" -> handleKey(msg.optString("k"))
            "clip" -> {
                val text = msg.optString("text")
                if (text.isNotEmpty()) {
                    val cm = getSystemService(Context.CLIPBOARD_SERVICE) as android.content.ClipboardManager
                    cm.setPrimaryClip(android.content.ClipData.newPlainText("pc", text))
                }
            }
            "pc-audio" -> setPcAudio(msg.optBoolean("on", false))
            "phone-audio" -> setPhoneLocalAudio(msg.optBoolean("on", false))
            "bye" -> {
                // 电脑端主动断开：这次镜像会话结束，释放录屏授权。
                // 网络临时断开走不到这里，会在 onDisconnected 里保留会话。
                teardown(notifyPc = false)
                CastState.setPhase(CastState.Phase.OFFLINE)
                CastState.update(
                    "电脑端已断开",
                    "点「重新连接」会重新发起一次投屏",
                    false,
                )
                stopSelf()
            }
            "pong" -> {
                val ts = msg.optLong("ts", 0L)
                if (ts > 0) {
                    // 单程大约是一半往返；显示上取整到毫秒就够了
                    val half = ((System.currentTimeMillis() - ts) / 2).toInt()
                    CastState.setLatency(half.coerceIn(0, 999))
                }
            }
            "reject" -> {
                teardown(notifyPc = false)
                if (msg.optString("reason") == "code") {
                    CastState.update("配对信息不对", "电脑端可能刷新过二维码，重新扫一次即可", false)
                } else {
                    CastState.update("二维码已过期", "电脑端刷新过二维码，请重新扫一次", false)
                }
                stopSelf()
            }
        }
    }

    /**
     * 电脑端首页「手机控制」发来的指令：手电筒、勿扰、响铃、跳设置、打字、开链接。
     * 一律回一条同 rid 的 {"t":"phone"}，电脑端按 ok/need/msg 决定提示。
     */
    private fun handlePhone(msg: JSONObject) {
        val rid = msg.optInt("rid", 0)
        val act = msg.optString("act")
        mainHandler.post {
            val reply = try {
                when (act) {
                    "status" -> PhoneControls.status(this)
                    "camera-page" -> CameraLauncher.open(this)
                    "torch" -> PhoneControls.torch(this, msg.optBoolean("on"))
                    "dnd" -> PhoneControls.setDnd(this, msg.optBoolean("on"))
                    "ring" -> {
                        PhoneControls.ring(this, msg.optBoolean("on"))
                        JSONObject().put("ok", true)
                    }
                    "settings" -> {
                        val ok = PhoneControls.openPanel(this, msg.optString("panel"))
                        JSONObject().put("ok", ok)
                            .put("msg", if (ok) "已请求手机打开设置，没弹出就看一眼通知栏" else "打不开手机设置")
                    }
                    "type" -> PhoneControls.typeText(msg.optString("text"))
                    "ime" -> PhoneControls.imeText(
                        this,
                        msg.optString("op", "text"),
                        msg.optString("text"),
                        msg.optInt("count", 1),
                    )
                    "ime-status" -> PhoneControls.imeStatus(this)
                    "open" -> PhoneControls.openUrl(this, msg.optString("url"))
                    else -> JSONObject().put("ok", false).put("msg", "手机端不认识这个操作")
                }
            } catch (e: Exception) {
                JSONObject().put("ok", false).put("msg", e.message ?: "手机端执行失败")
            }
            reply.put("t", "phone").put("rid", rid)
            sendJsonBg(reply)
        }
    }

    private fun sideOf(msg: JSONObject): Int = when (msg.optString("resolution")) {
        "4k" -> 3840
        "1080p" -> 1920
        "720p" -> 1280
        "480p" -> 854
        "custom" -> msg.optInt("custom_side", 1440)
        else -> 0
    }

    /** 编码器还没起时先把参数落到字段上，让第一帧就用对的尺寸。 */
    private fun applyConfigValues(msg: JSONObject) {
        sidePx = sideOf(msg)
        if (sidePx >= 3840) upscaleFallbackTried = false
        if (sidePx >= 1920) hdFallbackTried = false
        fps = msg.optInt("fps", fps).coerceIn(10, 60)
        bitrate = msg.optInt("bitrate_mbps", bitrate / 1_000_000).coerceIn(1, 50) * 1_000_000
        val c = msg.optString("codec", codecName)
        if (c.isNotBlank()) codecName = c
        recomputeOutSize()
    }

    private fun applyConfigFrom(msg: JSONObject) {
        val newFps = msg.optInt("fps", fps)
        val newMbps = msg.optInt("bitrate_mbps", bitrate / 1_000_000)
        val newCodec = msg.optString("codec", codecName)
        val side = sideOf(msg)
        // 必须回主线程：MediaCodec 与 VirtualDisplay 都在主线程创建
        mainHandler.post { applyConfig(side, newFps, newMbps, newCodec) }
    }

    private fun applyConfig(sidePx: Int, newFps: Int, newMbps: Int, newCodec: String) {
        if (projection == null) return
        this.sidePx = sidePx
        if (sidePx >= 3840) upscaleFallbackTried = false
        if (sidePx >= 1920) hdFallbackTried = false
        val (targetW, targetH) = computeOutSize()
        val targetFps = newFps.coerceIn(10, 60)
        val targetBitrate = newMbps.coerceIn(1, 50) * 1_000_000
        val targetCodec = if (newCodec.isBlank()) codecName else newCodec
        // 参数没变就别折腾编码器 —— 电脑端连上就下发一次配置，
        // 之前这里会立刻重建编码器，部分机型第二次创建直接失败，然后整条链路就断了。
        if (targetW == outW && targetH == outH && targetFps == fps &&
            targetBitrate == bitrate && targetCodec == codecName &&
            encoder != null && pumping.get()
        ) {
            return
        }
        stopVideo()
        outW = targetW
        outH = targetH
        fps = targetFps
        bitrate = targetBitrate
        codecName = targetCodec
        // 释放和重新申请编码器之间留一点空档，华为/荣耀这类 ROM 上紧接着创建容易失败
        mainHandler.postDelayed({
            if (projection == null || closing) return@postDelayed
            if (!startVideo()) return@postDelayed
            sendJsonBg(JSONObject().apply {
                put("t", "start")
                put("w", outW)
                put("h", outH)
                put("codec", codecName)
            })
            updateNotification("正在投屏 $outW×$outH · ${codecName.uppercase()}")
            CastState.update("正在投屏", "$outW×$outH · ${codecName.uppercase()} · ${fps}fps")
        }, 250)
    }

    private fun handleTouch(action: String, nx: Float, ny: Float) {
        val svc = ControlAccessibilityService.instance
        if (svc == null) {
            notify("请在 App 内开启“反向控制”无障碍服务")
            // 顺手告诉电脑端，那边能弹一条可见的提示，不用去手机上看
            sendJsonBg(JSONObject().apply { put("t", "control-hint") })
            return
        }
        val x = nx.coerceIn(0f, 1f) * screenW
        val y = ny.coerceIn(0f, 1f) * screenH
        // 灵敏度 1..10：越高，判定"拖动"的位移阈值越小、滑动更快
        val sens = sensitivity().coerceIn(1, 10)
        val threshold = screenW * (0.030f - sens * 0.0022f)
        when (action) {
            "down" -> {
                downX = x; downY = y; moved = false
                movePts.clear(); movePts.add(x); movePts.add(y)
            }
            "move" -> {
                if (abs(x - downX) > threshold || abs(y - downY) > threshold) moved = true
                if (moved) {
                    val n = movePts.size
                    val far = n < 2 || hypot(x - movePts[n - 2], y - movePts[n - 1]) > screenW * 0.006f
                    if (far) {
                        movePts.add(x); movePts.add(y)
                        // 点太多会让手势注入卡顿：抽稀一半，保留首尾
                        if (movePts.size > 64) {
                            val slim = ArrayList<Float>(64)
                            var i = 0
                            while (i < movePts.size) {
                                slim.add(movePts[i]); if (i + 1 < movePts.size) slim.add(movePts[i + 1])
                                i += 4
                            }
                            if (slim.size >= 4) slim[slim.size - 2] = movePts[movePts.size - 2]
                            if (slim.size >= 3) slim[slim.size - 1] = movePts[movePts.size - 1]
                            movePts.clear(); movePts.addAll(slim)
                        }
                    }
                }
            }
            "up" -> {
                val ms = (200 - sens * 8).coerceAtLeast(60).toLong()
                if (moved) {
                    movePts.add(x); movePts.add(y)
                    // 拖得越久/越远，手势时间越长，播放器进度条跟得更准
                    val dur = (140 + movePts.size / 2 * 14).toLong().coerceIn(180L, 900L)
                    svc.swipe(movePts.toFloatArray(), maxOf(ms, dur))
                } else {
                    // 点击用按下的位置：拖动一点点再抬手时，别再点到别处
                    svc.tap(downX, downY)
                }
            }
        }
    }

    private fun handleKey(key: String) {
        val svc = ControlAccessibilityService.instance ?: return
        when (key) {
            "back" -> svc.global(android.accessibilityservice.AccessibilityService.GLOBAL_ACTION_BACK)
            "home" -> svc.global(android.accessibilityservice.AccessibilityService.GLOBAL_ACTION_HOME)
            "recents" -> svc.global(android.accessibilityservice.AccessibilityService.GLOBAL_ACTION_RECENTS)
        }
    }

    // -------------------------------------------------------- 界面/悬浮控件入口
    fun isPaused(): Boolean = paused

    /** 暂停只是"不发画面和声音"，连接、心跳、编码器都留着，恢复时瞬间接上。 */
    fun setPaused(on: Boolean) {
        if (paused == on) return
        paused = on
        CastState.paused = on
        // 告诉电脑端：这是用户暂停，不是卡死，别触发"重启编码器"
        sendJsonBg(JSONObject().apply {
            put("t", "pause")
            put("on", on)
        })
        if (on) {
            audio?.stop()
            audio = null
            updateNotification("已暂停 · 在手机上点继续即可恢复")
            CastState.update("已暂停投屏", "电脑端停在最后一帧，点「继续投屏」接上", true)
        } else {
            if (audio == null) startAudio()
            updateNotification("正在投屏 $outW×$outH · ${codecName.uppercase()}")
            CastState.update("正在投屏", "$outW×$outH · ${codecName.uppercase()} · ${fps}fps", true)
        }
    }

    fun togglePaused(): Boolean {
        setPaused(!paused)
        return paused
    }

    // ---------------------------------------------------- 断开 / 免扫码重连
    /** 断开电脑连接，但保留录屏授权和 curHost/curPort/curCode，重连不用再扫码。 */
    fun disconnectKeepPairing(): Boolean {
        if (closing) return false
        if (softDisconnected) return false
        softDisconnected = true
        reconnectSeq.incrementAndGet()
        paused = false
        CastState.paused = false
        audio?.stop()
        audio = null
        pcAudio?.stop()
        pcAudio = null
        runCatching {
            ioExec.submit { runCatching { net?.sendJson(JSONObject().put("t", "bye")) } }
                .get(350, java.util.concurrent.TimeUnit.MILLISECONDS)
        }
        netGen.incrementAndGet()
        net?.close()
        net = null
        releaseWakeLock()
        updateNotification("已断开 · 配对信息已保留，可重连")
        CastState.setPhase(CastState.Phase.OFFLINE)
        CastState.update(
            "已断开连接",
            "已保留与 ${curPcName.ifBlank { "这台电脑" }} 的配对信息，点「重连」直接接上",
            false,
        )
        return true
    }

    /** 服务还在、录屏授权还在时，直接用保留的地址/口令重连。 */
    fun canReconnect(): Boolean = softDisconnected && projection != null && curHost.isNotBlank()

    fun isSoftDisconnected(): Boolean = softDisconnected

    fun isConnected(): Boolean = net != null && !softDisconnected && !closing

    /** 给电脑端发来的「投屏」请求用：当前这条会话的配对信息。 */
    fun currentPairInfo(): MainActivity.PairInfo? {
        if (curHost.isBlank()) return null
        return MainActivity.PairInfo(curHost, curPort, curToken, curPcName, curCode)
    }

    fun reconnect(): Boolean {
        if (!canReconnect()) return false
        paused = false
        CastState.paused = false
        acquireWakeLock()
        videoQueue.clear()
        val seq = reconnectSeq.incrementAndGet()
        val mySession = session.get()
        CastState.setPhase(CastState.Phase.RECONNECTING)
        CastState.update("正在重连 $curPcName…", "$curHost:$curPort · 使用已保留的配对信息", true)
        updateNotification("正在重连 $curPcName…")
        // 给用户一个明确的兜底：连接线程卡住或电脑端没响应，也不能一直停在“重连中”。
        mainHandler.postDelayed({
            if (seq == reconnectSeq.get() && !closing && softDisconnected) {
                CastState.setPhase(CastState.Phase.OFFLINE)
                CastState.update("重连超时", "电脑端没有响应。配对信息还在，确认电脑端开着后再点「重连」", false)
                updateNotification("重连超时 · 可再试")
            }
        }, 8000)
        Thread({
            runCatching {
                connectAndRun(
                    mySession,
                    0,
                    null,
                    startProjection = false,
                    keepOnFail = true,
                    connectAttempts = 2,
                    connectTimeoutMs = 2500,
                )
            }.onFailure { e ->
                // 连接线程里任何没兜住的异常，都不能让界面永远停在“正在重连中”。
                softDisconnected = true
                reconnectSeq.incrementAndGet()
                CastState.setPhase(CastState.Phase.OFFLINE)
                CastState.update(
                    "重连失败",
                    "重连异常：${e.message ?: e.javaClass.simpleName}。配对信息已保留，可再试",
                    false,
                )
                updateNotification("重连失败 · 可再试")
            }
        }, "cast-reconnect").start()
        return true
    }

    /** 用第二个虚拟显示抓一帧原尺寸画面存进相册，不动正在跑的编码器。 */
    fun captureScreenshot(onResult: (Boolean, String) -> Unit) {
        val proj = projection
        if (proj == null) {
            onResult(false, "先连上电脑再截图")
            return
        }
        ioExec.execute {
            var reader: android.media.ImageReader? = null
            var vd: android.hardware.display.VirtualDisplay? = null
            var image: android.media.Image? = null
            try {
                val w = screenW
                val h = screenH
                val r = android.media.ImageReader.newInstance(
                    w, h, android.graphics.PixelFormat.RGBA_8888, 3
                )
                reader = r
                vd = proj.createVirtualDisplay(
                    "shot",
                    w,
                    h,
                    resources.displayMetrics.densityDpi,
                    DisplayManager.VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR,
                    r.surface,
                    null,
                    null,
                )
                val deadline = SystemClock.elapsedRealtime() + 2200
                while (image == null && SystemClock.elapsedRealtime() < deadline) {
                    image = r.acquireLatestImage()
                    if (image == null) Thread.sleep(55)
                }
                val frame = image
                if (frame == null) {
                    onResult(false, "没抓到画面，稍后再试")
                    return@execute
                }
                val plane = frame.planes[0]
                val rowStride = plane.rowStride
                val bmp = android.graphics.Bitmap.createBitmap(w, h, android.graphics.Bitmap.Config.ARGB_8888)
                val dense = java.nio.ByteBuffer.allocateDirect(w * h * 4)
                val row = ByteArray(rowStride)
                val src = plane.buffer
                for (y in 0 until h) {
                    src.position(y * rowStride)
                    val n = minOf(rowStride, src.remaining())
                    src.get(row, 0, n)
                    dense.put(row, 0, minOf(n, w * 4))
                    if (n < w * 4) dense.put(ByteArray(w * 4 - n))
                }
                dense.rewind()
                bmp.copyPixelsFromBuffer(dense)
                val name = "MirrorDeck_" +
                    java.text.SimpleDateFormat("yyyyMMdd_HHmmss", java.util.Locale.US)
                        .format(java.util.Date()) + ".png"
                val values = android.content.ContentValues().apply {
                    put(MediaStore.Images.Media.DISPLAY_NAME, name)
                    put(MediaStore.Images.Media.MIME_TYPE, "image/png")
                    put(MediaStore.Images.Media.RELATIVE_PATH, "Pictures/MirrorDeck")
                    put(MediaStore.Images.Media.IS_PENDING, 1)
                }
                val uri = contentResolver.insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, values)
                    ?: throw IllegalStateException("相册不接收新文件")
                contentResolver.openOutputStream(uri)?.use {
                    bmp.compress(android.graphics.Bitmap.CompressFormat.PNG, 100, it)
                }
                values.clear()
                values.put(MediaStore.Images.Media.IS_PENDING, 0)
                contentResolver.update(uri, values, null, null)
                bmp.recycle()
                onResult(true, "已存到相册「MirrorDeck」")
            } catch (e: Exception) {
                Log.w(TAG, "screenshot failed", e)
                onResult(false, "截图失败：${e.message ?: e.javaClass.simpleName}")
            } finally {
                runCatching { image?.close() }
                runCatching { vd?.release() }
                runCatching { reader?.close() }
            }
        }
    }

    /** 手机 → 电脑传文件。传的时候视频让路，画面会稍微卡一点，但不会把连接挤断。 */
    fun sendFiles(uris: List<Uri>, onDone: (Int, String) -> Unit) {
        val client = net
        if (client == null || !isRunning) {
            onDone(0, "先连上电脑再发送")
            return
        }
        val sender = FileSender(this)
        val items = uris.map { sender.resolve(it) }
        Thread({
            transferring = true
            CastState.update("正在发送 ${items.size} 个文件…", "传文件时画面会稍微卡一点", true)
            var pct = -1
            val done = sender.send(client, items, { i, name, sent, total ->
                val p = if (total > 0) ((sent * 100) / total).toInt() else 0
                if (p != pct) {
                    pct = p
                    CastState.update("正在发送 $name", "$p% · 第 ${i + 1}/${items.size} 个", true)
                }
            }) { closing || net == null }
            transferring = false
            if (!closing) {
                CastState.update("已发送 $done 个文件", "电脑端「接收文件」里能看到", true)
            }
            onDone(done, if (done == 0) "一个都没发出去，检查电脑端是否还在配对页" else "")
        }, "cast-file-send").start()
    }

    /** 设置页改了画质参数：投屏中就重建编码器，没投屏就等下次生效。 */
    fun applyLocalPrefs() {
        val p = PhonePrefs.of(this)
        mainHandler.post {
            sidePx = p.sidePx()
            if (projection == null || encoder == null) {
                fps = p.fps
                bitrate = p.bitrateMbps * 1_000_000
                codecName = p.codec
                return@post
            }
            applyConfig(p.sidePx(), p.fps, p.bitrateMbps, p.codec)
        }
    }

    /** 触控灵敏度：电脑端每次拖动都换成手机屏坐标，手感全靠这里的阻尼。 */
    fun sensitivity(): Int = PhonePrefs.of(this).touchSensitivity

    // ------------------------------------------------------------------ 工具
    private fun measureScreen() {
        val wm = getSystemService(Context.WINDOW_SERVICE) as WindowManager
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            val b = wm.maximumWindowMetrics.bounds
            screenW = b.width(); screenH = b.height()
        } else {
            val dm = android.util.DisplayMetrics()
            @Suppress("DEPRECATION")
            wm.defaultDisplay.getRealMetrics(dm)
            screenW = dm.widthPixels; screenH = dm.heightPixels
        }
        recomputeOutSize()
    }

    /** 按长边目标算编码尺寸；长边目标不变，横竖屏只是把宽高对调。 */
    private fun computeOutSize(): Pair<Int, Int> {
        val longEdge = maxOf(screenW, screenH).coerceAtLeast(1)
        val scale = when {
            // 4K 是明确要求"真 4K"的档位：允许超过手机屏幕原生尺寸做上采样，
            // 否则 1088×2400 的机器永远只能输出 979×2160，用户一眼就看出是假 4K。
            sidePx >= 3840 -> sidePx.toFloat() / longEdge
            sidePx > 0 -> min(1f, sidePx.toFloat() / longEdge)
            else -> 1f
        }
        return ((screenW * scale).toInt() / 2 * 2).coerceAtLeast(2) to
            ((screenH * scale).toInt() / 2 * 2).coerceAtLeast(2)
    }

    private fun recomputeOutSize() {
        val (w, h) = computeOutSize()
        outW = w
        outH = h
    }

    // ------------------------------------------------------------ 转屏
    private fun startRotationWatch(mySession: Int) {
        if (displayListener != null) return
        val dm = getSystemService(Context.DISPLAY_SERVICE) as DisplayManager
        lastRotation = currentRotation(dm)
        val l = object : DisplayManager.DisplayListener {
            override fun onDisplayAdded(displayId: Int) {}
            override fun onDisplayRemoved(displayId: Int) {}
            override fun onDisplayChanged(displayId: Int) {
                if (displayId != android.view.Display.DEFAULT_DISPLAY) return
                val r = currentRotation(dm)
                if (r == lastRotation) return
                lastRotation = r
                onRotationChanged(mySession)
            }
        }
        runCatching { dm.registerDisplayListener(l, mainHandler) }
        displayListener = l
    }

    private fun stopRotationWatch() {
        val l = displayListener ?: return
        displayListener = null
        runCatching {
            (getSystemService(Context.DISPLAY_SERVICE) as DisplayManager).unregisterDisplayListener(l)
        }
    }

    private fun currentRotation(dm: DisplayManager): Int = runCatching {
        dm.getDisplay(android.view.Display.DEFAULT_DISPLAY)?.rotation ?: -1
    }.getOrDefault(-1)

    /**
     * 转屏后虚拟显示还是老尺寸的话，系统会把横屏画面硬缩进竖屏画布（或者在机型上直接吐黑帧），
     * 电脑端看到的就是黑屏/被切掉一大块。这里把编码器和虚拟显示按新朝向重建一次。
     */
    private fun onRotationChanged(mySession: Int) {
        if (closing || session.get() != mySession) return
        if (projection == null || encoder == null) return
        // 用户转动过程中系统会连发几次回调，等它稳定下来再动，避免连开编码器
        rotateToken++
        val token = rotateToken
        mainHandler.postDelayed({
            if (closing || session.get() != mySession || projection == null || token != rotateToken) {
                return@postDelayed
            }
            val oldW = outW
            val oldH = outH
            measureScreen()
            val (w, h) = computeOutSize()
            // 注意先记住旧尺寸再 measureScreen()：它会顺手把 outW/outH 也算一遍
            if (w == oldW && h == oldH) return@postDelayed
            Log.i(TAG, "rotation changed -> ${w}x$h")
            stopVideo()
            outW = w
            outH = h
            // 先报新尺寸，再起编码器：电脑端要先按新宽高把 ffmpeg 拉起来，
            // 否则新朝向的头几帧会被当成旧尺寸解，画面上先花一下。
            sendJsonBg(JSONObject().apply {
                put("t", "start")
                put("w", outW)
                put("h", outH)
                put("codec", codecName)
            })
            mainHandler.postDelayed({
                if (closing || session.get() != mySession || projection == null) return@postDelayed
                startVideoForRotation(mySession, attempt = 1)
            }, 220)
        }, 450)
    }

    /**
     * 转屏后重建编码器。部分 ROM 在刚释放完上一个编码器时立刻再创建会失败，
     * 所以失败后隔一会儿再试一次，两次都不行才把原因告诉电脑。
     */
    private fun startVideoForRotation(mySession: Int, attempt: Int) {
        if (closing || session.get() != mySession || projection == null) return
        if (startVideo()) {
            updateNotification("正在投屏 $outW×$outH · ${codecName.uppercase()}")
            CastState.update("正在投屏", "$outW×$outH · ${codecName.uppercase()} · ${fps}fps")
            return
        }
        if (attempt >= 2) {
            failToPc("转屏后重建编码器失败：请在手机上重新扫码投屏")
            return
        }
        mainHandler.postDelayed({ startVideoForRotation(mySession, attempt + 1) }, 900)
    }

    private fun createChannel() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val mgr = getSystemService(NotificationManager::class.java)
            val ch = NotificationChannel(CHANNEL_ID, "投屏服务", NotificationManager.IMPORTANCE_LOW)
            ch.description = "保持投屏连接"
            mgr.createNotificationChannel(ch)
            val req = NotificationChannel(
                REQUEST_CHANNEL_ID, "投屏请求", NotificationManager.IMPORTANCE_HIGH
            )
            req.description = "电脑端请求手机共享屏幕时提醒你"
            mgr.createNotificationChannel(req)
        }
    }

    private fun buildNotification(text: String): Notification {
        val open = PendingIntent.getActivity(
            this, 0, Intent(this, MainActivity::class.java),
            PendingIntent.FLAG_IMMUTABLE
        )
        val stop = PendingIntent.getService(
            this, 1, Intent(this, CastService::class.java).setAction(ACTION_STOP),
            PendingIntent.FLAG_IMMUTABLE
        )
        return Notification.Builder(this, CHANNEL_ID)
            .setContentTitle("MirrorDeck · 正在投屏到电脑")
            .setContentText(text)
            .setSmallIcon(android.R.drawable.stat_sys_upload)
            .setOngoing(true)
            .setContentIntent(open)
            .addAction(Notification.Action.Builder(null, "停止", stop).build())
            .build()
    }

    private fun updateNotification(text: String) {
        val mgr = getSystemService(NotificationManager::class.java)
        mgr.notify(NOTIF_ID, buildNotification(text))
    }

    /** 电脑端点「投屏」时，手机端的授权入口。 */
    private fun showProjectionRequestNotification() {
        val open = PendingIntent.getActivity(
            this,
            REQUEST_NOTIF_ID,
            Intent(this, MainActivity::class.java)
                .setAction(ACTION_REQUEST_PROJECTION)
                .addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        val notif = Notification.Builder(this, REQUEST_CHANNEL_ID)
            .setContentTitle("电脑请求投屏")
            .setContentText("点这里，在系统弹窗里允许共享屏幕")
            .setSmallIcon(android.R.drawable.stat_sys_upload)
            .setAutoCancel(true)
            .setContentIntent(open)
            .setPriority(Notification.PRIORITY_HIGH)
            .build()
        getSystemService(NotificationManager::class.java).notify(REQUEST_NOTIF_ID, notif)
        CastState.update("电脑请求投屏", "在手机弹窗里点「允许」即可开始", false)
        // 如果 App 刚好在前台，直接把授权页拉起来；后台被系统拦住也无妨，通知还在。
        runCatching {
            startActivity(
                Intent(this, MainActivity::class.java)
                    .setAction(ACTION_REQUEST_PROJECTION)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP)
            )
        }
    }

    private fun notify(text: String) {
        Log.w(TAG, text)
        updateNotification(text)
    }

    /** 投屏期间不让 CPU 睡：屏幕关掉后网络与编码继续跑，视频不会断在半路。 */
    private fun acquireWakeLock() {
        if (wakeLock != null) return
        runCatching {
            val pm = getSystemService(Context.POWER_SERVICE) as android.os.PowerManager
            val wl = pm.newWakeLock(android.os.PowerManager.PARTIAL_WAKE_LOCK, "yingchuang:cast")
            wl.setReferenceCounted(false)
            wl.acquire(6 * 60 * 60 * 1000L)
            wakeLock = wl
        }
    }

    private fun releaseWakeLock() {
        runCatching { wakeLock?.let { if (it.isHeld) it.release() } }
        wakeLock = null
    }

    /** 关闭当前会话：编码器、录屏、音频、连接全部收起。可重复调用。 */
    private fun teardown(notifyPc: Boolean) {
        if (closing) return
        closing = true
        netGen.incrementAndGet()
        reconnectSeq.incrementAndGet()
        CastState.setPhase(CastState.Phase.OFFLINE)
        paused = false
        softDisconnected = false
        transferring = false
        isRunning = false
        NotificationBridge.detach()
        session.incrementAndGet()
        pendingConfig = null
        preparing = false
        audio?.stop(); audio = null
        pcAudio?.stop(); pcAudio = null
        stopVideo()
        if (notifyPc) {
            runCatching {
                ioExec.submit { runCatching { net?.sendJson(JSONObject().put("t", "bye")) } }
                    .get(400, java.util.concurrent.TimeUnit.MILLISECONDS)
            }
        }
        net?.close()
        net = null
        releaseWakeLock()
        restorePhoneVolume()
        stopRotationWatch()
        runCatching { projection?.stop() }
        projection = null
        heartbeat = null
    }

    override fun onDestroy() {
        if (instance === this) instance = null
        unregisterLivePush()
        teardown(notifyPc = true)
        super.onDestroy()
    }
}

/** 手机端会话状态，供界面实时显示（服务线程写，主线程读）。 */
object CastState {
    /** 参考 NectarLink 的 LinkState：离线 / 正在连接 / 在线 / 重连中。 */
    enum class Phase { OFFLINE, CONNECTING, ONLINE, RECONNECTING }

    /** 状态回调用主线程——服务里的重连线程也会 update，直接碰 View 会闪退。 */
    private val uiHandler = Handler(Looper.getMainLooper())

    private fun onUi(r: Runnable) {
        if (Looper.myLooper() == Looper.getMainLooper()) r.run() else uiHandler.post(r)
    }

    @Volatile
    var phase: Phase = Phase.OFFLINE
        private set

    fun setPhase(p: Phase) {
        phase = p
    }

    @Volatile
    var status: String = "未连接"
        private set
    @Volatile
    var detail: String = "在电脑上打开「MirrorDeck」→「配对」，手机扫码或点「附近的电脑」"
        private set
    @Volatile
    var active: Boolean = false
        private set

    /** 只完成配对、等电脑点「投屏」；此时首页不该把按钮说成“重新连接”。 */
    @Volatile
    var standby: Boolean = false
        private set

    fun setStandby(value: Boolean) {
        standby = value
    }

    /** 首页三件套：分辨率、帧率、延迟。延迟是 ping 往返的一半，够用且真实。 */
    @Volatile
    var fps: Int = 0
        private set
    @Volatile
    var width: Int = 0
        private set
    @Volatile
    var height: Int = 0
        private set
    @Volatile
    var latencyMs: Int = -1

    /** 通知界面刷新指标（服务写、界面读）。 */
    fun setLatency(ms: Int) {
        latencyMs = ms
        onUi { metricsListener?.invoke() }
    }

    @Volatile
    var paused: Boolean = false

    @Volatile
    var pcName: String = ""

    /** 一行小提示，界面顶部用胶囊展示几秒。 */
    @Volatile
    var notice: String = ""

    /** 主线程回调（状态文案）。 */
    @Volatile
    var listener: ((String, String, Boolean) -> Unit)? = null

    /** 每秒的指标刷新，界面据此重画数字。 */
    @Volatile
    var metricsListener: (() -> Unit)? = null

    fun update(s: String, d: String, a: Boolean = true) {
        status = s
        detail = d
        // 软断开后，心跳/统计/延迟任务还可能晚到一条 update；不能让它把首页
        // 又改回「已连接」，否则按钮会一直停在「断开连接」。
        active = a && CastService.instance?.isSoftDisconnected() != true
        standby = false
        val l = listener
        onUi { l?.invoke(s, d, a); metricsListener?.invoke() }
    }

    fun metrics(fpsNow: Int, w: Int, h: Int, isPaused: Boolean) {
        fps = fpsNow
        width = w
        height = h
        paused = isPaused
        onUi { metricsListener?.invoke() }
    }

    fun notice(text: String) {
        notice = text
        onUi { metricsListener?.invoke() }
    }

    fun reset() = update("未连接", "在电脑上打开「MirrorDeck」→「配对」，手机扫码或点「附近的电脑」", false)
}

/**
 * AudioPlaybackCapture → 48 kHz / 16-bit / 双声道 PCM，每包 10ms。
 *
 * 照参考项目 NectarLink 的 SoundCapture 做：手机端不再压缩成 AAC，直接把
 * PCM 小包发到电脑，由电脑端的小抖动缓冲播放。AAC 编码器本身会攒帧，
 * 切到下一个视频时上一段声音会跟着延迟一起留下来；PCM 10ms 一包没有这层
 * 编码缓冲，电脑端再把积压裁到几十毫秒，旧声音就不会拖到下一个视频。
 */
private class AudioCapture(
    private val net: NetClient,
    private val projProvider: () -> MediaProjection?,
    /** 手机静音且用户关掉了"静音也出声"时，音频只读不发。 */
    private val allowed: () -> Boolean = { true },
) {
    companion object {
        private const val RATE = 48000
        private const val CHANNELS = 2
        private const val PACKET_MS = 10
        private const val PACKET_BYTES = RATE / 1000 * PACKET_MS * 2 * CHANNELS
    }

    private var record: AudioRecord? = null
    private val running = AtomicBoolean(false)
    private var thread: Thread? = null

    fun start(): Boolean {
        val proj = projProvider() ?: return false
        try {
            val config = AudioPlaybackCaptureConfiguration.Builder(proj)
                .addMatchingUsage(AudioAttributes.USAGE_MEDIA)
                .addMatchingUsage(AudioAttributes.USAGE_GAME)
                .addMatchingUsage(AudioAttributes.USAGE_UNKNOWN)
                .build()
            val format = AudioFormat.Builder()
                .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                .setSampleRate(RATE)
                .setChannelMask(AudioFormat.CHANNEL_IN_STEREO)
                .build()
            val minBuf = AudioRecord.getMinBufferSize(
                RATE, AudioFormat.CHANNEL_IN_STEREO, AudioFormat.ENCODING_PCM_16BIT
            )
            record = AudioRecord.Builder()
                .setAudioFormat(format)
                // 和参考项目一样留 80ms 的采集缓冲：太小会断音，太大又会把
                // 上一段声音拖过来；PCM 包本身只有 10ms，80ms 足够抗抖动。
                .setBufferSizeInBytes(maxOf(minBuf, PACKET_BYTES * 8))
                .setAudioPlaybackCaptureConfig(config)
                .build()
            record?.startRecording()
            if (record?.recordingState != AudioRecord.RECORDSTATE_RECORDING) {
                Log.w("AudioCapture", "record not started, state=${record?.recordingState}")
                return false
            }
        } catch (e: Exception) {
            Log.w("AudioCapture", "start failed", e)
            return false
        }
        running.set(true)
        thread = Thread({ pump() }, "audio-pump").apply {
            isDaemon = true
            start()
        }
        return true
    }

    private fun pump() {
        // 采音比普通后台线程更吃时序，和参考项目一样提到最高优先级。
        android.os.Process.setThreadPriority(android.os.Process.THREAD_PRIORITY_URGENT_AUDIO)
        val pcm = ByteArray(PACKET_BYTES)
        // 先告诉电脑端接下来是 PCM；旧版电脑不认这条消息，仍会把音频当 AAC，
        // 所以新手机要配新电脑。新版电脑收到后切到 PCM 抖动缓冲。
        net.sendJson(org.json.JSONObject().apply {
            put("t", "audio_cfg")
            put("codec", "pcm")
            put("rate", RATE)
            put("ch", CHANNELS)
            put("packet_ms", PACKET_MS)
        })
        while (running.get()) {
            val n = try {
                record?.read(pcm, 0, pcm.size) ?: -1
            } catch (e: Exception) {
                -1
            }
            if (n <= 0) continue
            if (!allowed()) continue
            net.sendAudio(pcm, 0, n)
        }
    }

    fun stop() {
        running.set(false)
        thread?.join(400)
        thread = null
        runCatching { record?.stop() }
        runCatching { record?.release() }
        record = null
    }
}
