package com.yingchuang.cast

import android.Manifest
import android.app.Activity
import android.app.Dialog
import android.content.Intent
import android.content.ContentUris
import android.content.pm.PackageManager
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.ColorDrawable
import android.media.projection.MediaProjectionManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.MediaStore
import android.text.TextUtils
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.view.WindowManager
import android.widget.Button
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import androidx.activity.result.IntentSenderRequest
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import com.journeyapps.barcodescanner.ScanContract
import com.journeyapps.barcodescanner.ScanOptions

/** 一页 Tab。页面自己管刷新，壳只负责切换。 */
abstract class TabPage(val act: MainActivity) {
    abstract val view: View
    open fun onShow() {}
    open fun onTick() {}
    open fun onHide() {}
}

class MainActivity : AppCompatActivity() {

    companion object {
        /** 电脑端点「接续相机」时，打开 App 直接落到相机页。 */
        const val EXTRA_OPEN_CAMERA = "com.yingchuang.cast.OPEN_CAMERA"

        /** 悬浮控件要回调"横竖屏切换""停止投屏"，同一个进程里直接拿当前界面。 */
        @Volatile
        var current: MainActivity? = null
        /** App 是否真的在前台。current 只表示 Activity 还在，退到后台时并不为空。 */
        @Volatile
        var foreground = false
            private set
    }

    data class PairInfo(
        val host: String,
        val port: Int,
        val token: String,
        val pcName: String,
        val code: String = "",
    )

    private lateinit var content: FrameLayout
    private lateinit var bottomBar: LinearLayout
    private val pages = LinkedHashMap<String, TabPage>()
    private val tabItems = HashMap<String, LinearLayout>()
    private var currentKey = "home"
    private var lastPage = "home"
    private var pendingOpenCamera = false
    private var pending: PairInfo? = null
    private var validatingBeacon = false

    private val stateListener: (String, String, Boolean) -> Unit = { _, _, _ -> dispatchTick() }
    private val metricsListener: () -> Unit = { dispatchTick() }

    private val scanLauncher = registerForActivityResult(ScanContract()) { result ->
        val content = result.contents
        if (!content.isNullOrBlank()) onScanned(content)
    }

    private var filePickCallback: ((List<Uri>) -> Unit)? = null
    private val filePicker = registerForActivityResult(
        androidx.activity.result.contract.ActivityResultContracts.OpenMultipleDocuments()
    ) { uris ->
        filePickCallback?.invoke(uris ?: emptyList())
    }

    /** 从系统文件选择器挑文件（多选），结果回到调用页。 */
    fun pickFiles(cb: (List<Uri>) -> Unit) {
        filePickCallback = cb
        runCatching { filePicker.launch(arrayOf("*/*")) }
            .onFailure { toast("这台手机没有可用的文件选择器") }
    }

    private val projectionLauncher = registerForActivityResult(
        androidx.activity.result.contract.ActivityResultContracts.StartActivityForResult()
    ) { result ->
        val info = pending
        if (result.resultCode != Activity.RESULT_OK || result.data == null || info == null) {
            CastState.update("已取消投屏", "手机没有授权录屏，电脑端不会收到画面", false)
            return@registerForActivityResult
        }
        val intent = Intent(this, CastService::class.java).apply {
            action = CastService.ACTION_START
            putExtra(CastService.EXTRA_HOST, info.host)
            putExtra(CastService.EXTRA_PORT, info.port)
            putExtra(CastService.EXTRA_TOKEN, info.token)
            putExtra(CastService.EXTRA_CODE, info.code)
            putExtra(CastService.EXTRA_PC_NAME, info.pcName)
            putExtra(CastService.EXTRA_RESULT_CODE, result.resultCode)
            putExtra(CastService.EXTRA_RESULT_DATA, result.data)
        }
        ContextCompat.startForegroundService(this, intent)
        CastState.update("正在连接 ${info.pcName}…", "画面通常 1～2 秒后出现在电脑上", true)
        PhonePrefs.of(this).remember(info.host, info.port, info.pcName, info.code, info.token)
        if (PhonePrefs.of(this).floatWidget) FloatService.show(this)
    }

    private var deletePhotosIds: List<Long> = emptyList()
    private var deletePhotosCallback: ((Int, String) -> Unit)? = null
    private val deletePhotosLauncher = registerForActivityResult(
        androidx.activity.result.contract.ActivityResultContracts.StartIntentSenderForResult()
    ) { result ->
        val cb = deletePhotosCallback
        val ids = deletePhotosIds
        deletePhotosCallback = null
        deletePhotosIds = emptyList()
        if (result.resultCode != Activity.RESULT_OK) {
            cb?.invoke(0, "cancelled")
            return@registerForActivityResult
        }
        var left = 0
        ids.forEach { id ->
            val uri = ContentUris.withAppendedId(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, id)
            val exists = runCatching {
                contentResolver.query(uri, arrayOf(MediaStore.Images.Media._ID), null, null, null)
                    ?.use { it.moveToFirst() } ?: false
            }.getOrDefault(false)
            if (exists) left++
        }
        cb?.invoke(ids.size - left, "")
    }

    /** 电脑端点删除时由 CastService 调进来；系统会弹一次删除确认。 */
    fun requestDeletePhotos(ids: List<Long>, callback: (Int, String) -> Unit) {
        if (ids.isEmpty()) {
            callback(0, "")
            return
        }
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.R) {
            var deleted = 0
            ids.forEach { id ->
                val uri = ContentUris.withAppendedId(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, id)
                if (runCatching { contentResolver.delete(uri, null, null) }.getOrDefault(0) > 0) deleted++
            }
            callback(deleted, "")
            return
        }
        deletePhotosIds = ids
        deletePhotosCallback = callback
        runCatching {
            val uris = ids.map {
                ContentUris.withAppendedId(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, it)
            }
            val pending = MediaStore.createDeleteRequest(contentResolver, uris)
            deletePhotosLauncher.launch(IntentSenderRequest.Builder(pending.intentSender).build())
        }.onFailure {
            deletePhotosIds = emptyList()
            deletePhotosCallback = null
            callback(0, it.message ?: "无法打开系统删除确认")
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        pendingOpenCamera = intent?.getBooleanExtra(EXTRA_OPEN_CAMERA, false) == true
        buildShell()
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            if (checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
                requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), 12)
            }
        }
        // 电脑端「短信 / 相册」页要读这两类数据，先把权限要到手，否则那边只会看到空白
        askLibraryPermissions()
        // 打开过一次就把「后台待命」常驻起来：之后 App 切后台/被划掉，
        // 电脑点手电筒、勿扰、查找手机也能直接落到手机上
        BridgeService.start(this)
    }

    private fun askLibraryPermissions() {
        val need = mutableListOf<String>()
        val media = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU)
            Manifest.permission.READ_MEDIA_IMAGES
        else
            Manifest.permission.READ_EXTERNAL_STORAGE
        if (checkSelfPermission(media) != PackageManager.PERMISSION_GRANTED) need += media
        if (checkSelfPermission(Manifest.permission.READ_SMS) != PackageManager.PERMISSION_GRANTED) {
            need += Manifest.permission.READ_SMS
        }
        // 新短信到达要第一时间推给电脑，得能收到系统广播
        if (checkSelfPermission(Manifest.permission.RECEIVE_SMS) != PackageManager.PERMISSION_GRANTED) {
            need += Manifest.permission.RECEIVE_SMS
        }
        if (need.isNotEmpty()) requestPermissions(need.toTypedArray(), 13)
    }

    override fun onResume() {
        super.onResume()
        current = this
        foreground = true
        CastState.listener = stateListener
        CastState.metricsListener = metricsListener
        // 从系统权限框/相册回来，相机页要重新开预览
        if (pendingOpenCamera) {
            pendingOpenCamera = false
            openPage("camera")
        } else if (currentKey == "camera") {
            pages["camera"]?.onShow()
        }
        dispatchTick()
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        if (intent.getBooleanExtra(EXTRA_OPEN_CAMERA, false)) {
            if (foreground) openPage("camera") else pendingOpenCamera = true
        }
    }

    override fun onPause() {
        foreground = false
        if (CastState.listener === stateListener) CastState.listener = null
        if (CastState.metricsListener === metricsListener) CastState.metricsListener = null
        // 退到后台就释放摄像头，别让相机指示灯一直亮
        if (currentKey == "camera") pages["camera"]?.onHide()
        super.onPause()
    }

    override fun onRequestPermissionsResult(
        requestCode: Int,
        permissions: Array<out String>,
        grantResults: IntArray,
    ) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == CameraPage.REQ_CAMERA) {
            if (grantResults.firstOrNull() == PackageManager.PERMISSION_GRANTED) {
                pages["camera"]?.onShow()
            } else {
                toast("没有相机权限，打不开取景")
            }
        }
    }

    @Deprecated("系统返回键：相机页先退回上一页")
    override fun onBackPressed() {
        if (currentKey == "camera") {
            goBackFromCamera()
            return
        }
        if (currentKey == "params" || currentKey == "about" || currentKey == "help") {
            openPage("settings")
            return
        }
        @Suppress("DEPRECATION")
        super.onBackPressed()
    }

    override fun onDestroy() {
        foreground = false
        if (current === this) current = null
        super.onDestroy()
    }

    // ------------------------------------------------------------------ 壳
    private fun buildShell() {
        val frame = FrameLayout(this).apply { setBackgroundColor(Ui.BG) }

        val column = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        content = FrameLayout(this)
        column.addView(content, LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f
        ))

        bottomBar = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(0xF20A0F14.toInt())
        }
        bottomBar.addView(View(this).apply { setBackgroundColor(0x1FFFFFFF) }, LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, 1
        ))
        val tabRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            setPadding(
                Ui.dp(this@MainActivity, 8), Ui.dp(this@MainActivity, 2),
                Ui.dp(this@MainActivity, 8), Ui.dp(this@MainActivity, 8)
            )
        }
        bottomBar.addView(tabRow, LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT
        ))
        column.addView(bottomBar, LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT
        ))

        for ((key, label, icon) in listOf(
            Triple("home", "首页", "home"),
            Triple("devices", "设备", "monitor"),
            Triple("files", "文件", "files"),
            Triple("settings", "设置", "settings"),
        )) {
            val item = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                gravity = Gravity.CENTER
                setPadding(0, Ui.dp(this@MainActivity, 8), 0, Ui.dp(this@MainActivity, 4))
                isClickable = true
                setOnClickListener { openPage(key) }
            }
            val iconView = IconView(this, icon, 23, Ui.TEXT3)
            item.addView(iconView, LinearLayout.LayoutParams(
                Ui.dp(this@MainActivity, 23), Ui.dp(this@MainActivity, 23)
            ).apply { gravity = Gravity.CENTER_HORIZONTAL })
            val tv = Ui.text(this, label, 10.5f, Ui.TEXT3).apply {
                gravity = Gravity.CENTER
                setPadding(0, Ui.dp(this@MainActivity, 4), 0, 0)
            }
            item.addView(tv)
            tabItems[key] = item
            tabRow.addView(item, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
            item.setTag(iconView to tv)
        }

        pages["home"] = HomePage(this)
        pages["devices"] = DevicesPage(this)
        pages["files"] = FilesPage(this)
        pages["settings"] = SettingsPage(this)
        pages["params"] = ParamsPage(this)
        pages["about"] = AboutPage(this)
        // 权限与帮助从设置进入，不再占底部导航。
        pages["help"] = MinePage(this)
        // 相机不是 Tab：从首页右上角进，进去后隐藏底栏做全屏取景
        pages["camera"] = CameraPage(this)
        for ((key, page) in pages) {
            val holder = FrameLayout(this).apply {
                addView(page.view, FrameLayout.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT
                ))
                visibility = if (key == currentKey) View.VISIBLE else View.GONE
            }
            content.addView(holder, FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT
            ))
            page.view.tag = holder
        }

        frame.addView(column, FrameLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT
        ))
        setContentView(frame)
        paintTabs()
        pages[currentKey]?.onShow()
    }

    private fun paintTabs() {
        for ((key, item) in tabItems) {
            val (icon, label) = item.tag as Pair<IconView, TextView>
            val on = key == currentKey ||
                (key == "settings" && (currentKey == "params" || currentKey == "about" || currentKey == "help"))
            icon.setColor(if (on) Ui.ACCENT else Ui.TEXT3)
            label.setTextColor(if (on) Ui.ACCENT else Ui.TEXT3)
            label.setTypeface(label.typeface, if (on) Typeface.BOLD else Typeface.NORMAL)
        }
    }

    fun openPage(key: String) {
        if (pages[key] == null) return
        if (key == currentKey) {
            if (key != "camera") pages[key]?.onShow()
            return
        }
        pages[currentKey]?.onHide()
        if (currentKey != "camera") lastPage = currentKey
        currentKey = key
        for ((k, page) in pages) {
            val shown = k == key
            page.view.parent?.let { (it as? View)?.visibility = if (shown) View.VISIBLE else View.GONE }
            if (shown) page.onShow()
        }
        // 相机/参数/关于/帮助是二级页，不留底部导航
        bottomBar.visibility = if (key == "camera" || key == "params" || key == "about" || key == "help") {
            View.GONE
        } else {
            View.VISIBLE
        }
        paintTabs()
    }

    /** 电脑端点「接续相机」：App 已打开就直接切相机页，不在前台就等回到前台再切。 */
    fun openCameraPageFromPc() {
        if (foreground) {
            pendingOpenCamera = false
            openPage("camera")
        } else {
            pendingOpenCamera = true
        }
    }

    /** 电脑端要拿摄像头做「手机作为摄像头」时，先让相机页让出 CameraX。 */
    fun isCameraPageOpen(): Boolean = foreground && currentKey == "camera"

    fun closeCameraPageForPc() {
        if (currentKey == "camera") goBackFromCamera()
    }

    /** 相机左上角返回：回到进来之前那一页。 */
    fun goBackFromCamera() {
        openPage(if (lastPage == "camera") "home" else lastPage)
    }

    fun page(key: String): TabPage? = pages[key]

    private fun dispatchTick() {
        pages[currentKey]?.onTick()
    }

    // ------------------------------------------------------------------ 扫码/配对
    fun startScan() {
        val options = ScanOptions().apply {
            setCaptureActivity(ScanActivity::class.java)
            setDesiredBarcodeFormats(ScanOptions.QR_CODE)
            setPrompt("")
            setBeepEnabled(false)
            setOrientationLocked(true)
            setBarcodeImageEnabled(false)
        }
        scanLauncher.launch(options)
    }

    private fun onScanned(content: String) {
        val info = parse(content)
        if (info == null) {
            toast("这不是MirrorDeck的二维码，请扫电脑端「无线配对」页上的码")
            return
        }
        askConfirm(info)
    }

    fun connectTo(device: PairedDevice) {
        CastState.update("正在连接 ${device.name}…", "用记下的凭据直接连", true)
        Thread({
            val ok = runCatching {
                java.net.Socket().use { s ->
                    s.connect(java.net.InetSocketAddress(device.host, device.port), 1500)
                }
                true
            }.getOrDefault(false)
            runOnUiThread {
                if (ok) askConfirm(PairInfo(device.host, device.port, device.token, device.name, device.code))
                else CastState.update(
                    "连不上 ${device.name}",
                    "电脑端要开着「无线配对」页；换了 Wi-Fi 的话重新扫一次码",
                    false,
                )
            }
        }, "pair-probe").start()
    }

    fun connectToBeacon(beacon: PcBeacon) {
        if (validatingBeacon) return
        validatingBeacon = true
        val known = PhonePrefs.of(this).devices().firstOrNull { it.host == beacon.host }
        CastState.update(
            "正在校验 ${beacon.name}…",
            "确认电脑还在线、当前配对是否仍然有效",
            true,
        )
        Thread({
            var info: PairInfo? = null
            var error = ""
            fun fail(text: String) {
                if (error.isBlank()) error = text
            }
            try {
                // 列表里的 token 可能是十几秒前广播出来的，先把名片重新要一遍。
                val live = LanDiscovery.probe(beacon.host)
                val fresh = live.beacon
                if (live.denied) {
                    fail("这台电脑拒绝了当前请求，请刷新列表后再试")
                } else if (fresh != null && beacon.id.isNotBlank() &&
                    fresh.id.isNotBlank() && fresh.id != beacon.id
                ) {
                    fail("这个地址现在对应的是另一台电脑，请刷新附近的电脑列表")
                } else if (fresh != null && fresh.open && fresh.token.isNotBlank()) {
                    // 使用刚刚拿到的 token，不用 Beacon 缓存里的旧 token。
                    info = PairInfo(
                        beacon.host,
                        fresh.port,
                        fresh.token,
                        fresh.name.ifBlank { beacon.name },
                    )
                } else {
                    val code = known?.code.orEmpty()
                    if (code.isBlank()) {
                        fail("电脑没有处于可一键连接状态，请在电脑端打开「配对」页，或重新扫码")
                    } else {
                        // 有历史配对码也必须现场验证；码已经轮换就直接拒绝，不拿缓存硬连。
                        val checked = LanDiscovery.probe(beacon.host, code)
                        val checkedBeacon = checked.beacon
                        when {
                            checked.denied -> fail("这台电脑的配对码已经失效，请重新扫码或输入新的配对码")
                            checkedBeacon == null -> fail("电脑没有实时响应，无法确认配对是否有效")
                            beacon.id.isNotBlank() && checkedBeacon.id.isNotBlank() &&
                                checkedBeacon.id != beacon.id ->
                                fail("这个地址现在对应的是另一台电脑，请刷新附近的电脑列表")
                            else -> info = PairInfo(
                                beacon.host,
                                checkedBeacon.port,
                                "",
                                checkedBeacon.name.ifBlank { beacon.name },
                                code,
                            )
                        }
                    }
                }
            } catch (e: Exception) {
                fail("校验失败：${e.message ?: "网络异常"}")
            }
            runOnUiThread {
                validatingBeacon = false
                val ready = info
                if (ready != null) {
                    askConfirm(ready)
                } else {
                    val text = error.ifBlank { "无法连接这台电脑，请刷新列表后重试" }
                    CastState.update("无法连接 ${beacon.name}", text, false)
                    toast(text)
                }
            }
        }, "pair-live-check").start()
    }

    fun askConfirm(info: PairInfo) {
        pending = info
        sheet(
            title = "投屏到「${info.pcName}」？",
            message = "确认后手机把画面和声音实时发到这台电脑，随时可以在手机上或电脑端停止。",
            content = null,
            confirmText = "开始投屏",
        ) { d ->
            d.dismiss()
            requestProjection(info)
        }
    }

    private fun parse(content: String): PairInfo? {
        if (TextUtils.isEmpty(content)) return null
        val uri = runCatching { Uri.parse(content) }.getOrNull() ?: return null
        if (uri.scheme != "mira" || uri.host != "pair") return null
        val host = uri.getQueryParameter("h") ?: return null
        val port = uri.getQueryParameter("p")?.toIntOrNull() ?: 8788
        val token = uri.getQueryParameter("t") ?: return null
        val code = uri.getQueryParameter("c").orEmpty()
        val name = uri.getQueryParameter("n") ?: "电脑"
        return PairInfo(host, port, token, name, code)
    }

    private fun requestProjection(info: PairInfo) {
        CastState.update("正在连接 ${info.pcName}…", "系统接下来会询问录屏权限，选择“立即开始”", true)
        val mgr = getSystemService(MEDIA_PROJECTION_SERVICE) as MediaProjectionManager
        projectionLauncher.launch(mgr.createScreenCaptureIntent())
    }

    // ------------------------------------------------------------------ 通用
    fun stopCast() {
        startService(Intent(this, CastService::class.java).setAction(CastService.ACTION_STOP))
        FloatService.hide(this)
    }

    fun toast(text: String) = Toast.makeText(this, text, Toast.LENGTH_SHORT).show()

    /** 深色弹窗基座：跟页面同一套底色/圆角/描边，替掉系统默认的白底 AlertDialog。 */
    fun sheet(
        title: String,
        message: String,
        content: View?,
        confirmText: String,
        onConfirm: (Dialog) -> Unit,
    ): Dialog {
        val dlg = Dialog(this)
        val card = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = Ui.ink(this@MainActivity, 0xFF161B22.toInt(), 20f, 1, 0xFF2B3440.toInt())
            setPadding(Ui.dp(this@MainActivity, 22), Ui.dp(this@MainActivity, 21), Ui.dp(this@MainActivity, 22), Ui.dp(this@MainActivity, 14))
        }
        card.addView(Ui.text(this, title, 18f, 0xFFEDF1F7.toInt(), true))
        if (message.isNotEmpty()) {
            card.addView(Ui.caption(this, message, 12.5f, Ui.TEXT2).apply {
                setLineSpacing(Ui.dp(this@MainActivity, 4).toFloat(), 1f)
            }, LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT
            ).apply { topMargin = Ui.dp(this@MainActivity, 9) })
        }
        if (content != null) {
            card.addView(content, LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT
            ).apply { topMargin = Ui.dp(this@MainActivity, 18) })
        }

        val bar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.END or Gravity.CENTER_VERTICAL
        }
        val cancel = Button(this).apply {
            text = "取消"
            isAllCaps = false
            textSize = 13.5f
            setTextColor(Ui.TEXT2)
            stateListAnimator = null
            background = Ui.ink(this@MainActivity, Color.TRANSPARENT, 11f)
            minWidth = 0
            minimumWidth = 0
            setPadding(Ui.dp(this@MainActivity, 16), 0, Ui.dp(this@MainActivity, 16), 0)
            setOnClickListener { dlg.dismiss() }
        }
        bar.addView(cancel, LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.WRAP_CONTENT, Ui.dp(this@MainActivity, 42)
        ))
        val ok = Ui.primary(this, confirmText, 42).apply {
            textSize = 14f
            setPadding(Ui.dp(this@MainActivity, 24), 0, Ui.dp(this@MainActivity, 24), 0)
            setOnClickListener { onConfirm(dlg) }
        }
        bar.addView(ok, LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.WRAP_CONTENT, Ui.dp(this@MainActivity, 42)
        ).apply { leftMargin = Ui.dp(this@MainActivity, 8) })
        card.addView(bar, LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT
        ).apply { topMargin = Ui.dp(this@MainActivity, 18) })

        dlg.setContentView(card)
        dlg.setCanceledOnTouchOutside(true)
        dlg.show()
        dlg.window?.apply {
            setBackgroundDrawable(ColorDrawable(Color.TRANSPARENT))
            addFlags(WindowManager.LayoutParams.FLAG_DIM_BEHIND)
            setDimAmount(0.62f)
            setLayout(
                (resources.displayMetrics.widthPixels * 0.88f).toInt(),
                ViewGroup.LayoutParams.WRAP_CONTENT,
            )
        }
        return dlg
    }

    fun scrollPage(build: (LinearLayout) -> Unit): View {
        val col = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(Ui.dp(this@MainActivity, 18), Ui.dp(this@MainActivity, 26), Ui.dp(this@MainActivity, 18), Ui.dp(this@MainActivity, 30))
        }
        build(col)
        return ScrollView(this).apply {
            isFillViewport = true
            overScrollMode = View.OVER_SCROLL_NEVER
            addView(col, ViewGroup.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT
            ))
        }
    }

    fun switchToLandscape() {
        val now = resources.configuration.orientation
        requestedOrientation = if (now == android.content.res.Configuration.ORIENTATION_LANDSCAPE) {
            android.content.pm.ActivityInfo.SCREEN_ORIENTATION_PORTRAIT
        } else {
            android.content.pm.ActivityInfo.SCREEN_ORIENTATION_LANDSCAPE
        }
    }
}
