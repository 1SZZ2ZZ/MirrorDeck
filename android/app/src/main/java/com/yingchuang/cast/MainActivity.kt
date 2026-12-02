package com.yingchuang.cast

import android.Manifest
import android.app.Activity
import android.app.Dialog
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.ColorDrawable
import android.graphics.drawable.GradientDrawable
import android.media.projection.MediaProjectionManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.text.InputFilter
import android.text.InputType
import android.text.TextUtils
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.view.WindowManager
import android.widget.Button
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import com.journeyapps.barcodescanner.ScanContract
import com.journeyapps.barcodescanner.ScanOptions

/** 一页 Tab。页面自己管刷新，壳只负责切换。 */
abstract class TabPage(val act: MainActivity) {
    abstract val view: View
    open fun onShow() {}
    open fun onTick() {}
}

class MainActivity : AppCompatActivity() {

    companion object {
        /** 悬浮控件要回调"横竖屏切换""停止投屏"，同一个进程里直接拿当前界面。 */
        @Volatile
        var current: MainActivity? = null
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
    private var pending: PairInfo? = null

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
        PhonePrefs.of(this).remember(info.host, info.port, info.pcName, info.code)
        if (PhonePrefs.of(this).floatWidget) FloatService.show(this)
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        buildShell()
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            if (checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
                requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), 12)
            }
        }
        // 电脑端「短信 / 相册」页要读这两类数据，先把权限要到手，否则那边只会看到空白
        askLibraryPermissions()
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
        CastState.listener = stateListener
        CastState.metricsListener = metricsListener
        dispatchTick()
    }

    override fun onPause() {
        if (CastState.listener === stateListener) CastState.listener = null
        if (CastState.metricsListener === metricsListener) CastState.metricsListener = null
        super.onPause()
    }

    override fun onDestroy() {
        if (current === this) current = null
        super.onDestroy()
    }

    // ------------------------------------------------------------------ 壳
    private fun buildShell() {
        val frame = FrameLayout(this)

        frame.addView(
            ImageView(this).apply {
                setImageResource(R.drawable.app_bg)
                scaleType = ImageView.ScaleType.CENTER_CROP
                setBackgroundColor(Ui.BG)
            },
            FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT
            ),
        )
        frame.addView(
            View(this).apply {
                background = GradientDrawable(
                    GradientDrawable.Orientation.TOP_BOTTOM,
                    intArrayOf(0x660B0E13.toInt(), 0xAD0B0E13.toInt(), 0xF00B0E13.toInt()),
                )
            },
            FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT
            ),
        )

        val column = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        content = FrameLayout(this)
        column.addView(content, LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f
        ))

        bottomBar = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(0xF211151C.toInt())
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
            Triple("files", "文件", "files"),
            Triple("settings", "设置", "settings"),
            Triple("mine", "我的", "user"),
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
        pages["files"] = FilesPage(this)
        pages["settings"] = SettingsPage(this)
        pages["mine"] = MinePage(this)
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
            val on = key == currentKey
            icon.setColor(if (on) Ui.ACCENT else Ui.TEXT3)
            label.setTextColor(if (on) Ui.ACCENT else Ui.TEXT3)
            label.setTypeface(label.typeface, if (on) Typeface.BOLD else Typeface.NORMAL)
        }
    }

    fun openPage(key: String) {
        if (pages[key] == null) return
        currentKey = key
        for ((k, page) in pages) {
            val shown = k == key
            page.view.parent?.let { (it as? View)?.visibility = if (shown) View.VISIBLE else View.GONE }
            if (shown) page.onShow()
        }
        paintTabs()
    }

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

    fun askPairCode(host: String? = null, name: String? = null) {
        val input = EditText(this).apply {
            inputType = InputType.TYPE_CLASS_NUMBER
            filters = arrayOf(InputFilter.LengthFilter(6))
            textSize = 26f
            setTextColor(Ui.TEXT)
            gravity = Gravity.CENTER
            letterSpacing = 0.28f
            includeFontPadding = false
            setHint("000000")
            setHintTextColor(0xFF39424F.toInt())
            setPadding(0, Ui.dp(this@MainActivity, 9), 0, Ui.dp(this@MainActivity, 11))
            background = Ui.ink(this@MainActivity, 0xFF0F1319.toInt(), 13f, 1, 0xFF333C48.toInt())
        }
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            addView(Ui.caption(this@MainActivity, "电脑屏幕上的 6 位数字", 11.5f, Ui.TEXT3).apply {
                setPadding(Ui.dp(this@MainActivity, 2), 0, 0, Ui.dp(this@MainActivity, 7))
            })
            addView(input, LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, Ui.dp(this@MainActivity, 64)
            ))
        }
        val target = if (name.isNullOrBlank()) "电脑" else name
        val dlg = sheet(
            title = "输入「$target」的配对码",
            message = "电脑端「无线配对」页上那 6 位数字。手机和电脑要在同一个 Wi-Fi。",
            content = box,
            confirmText = "找这台电脑",
        ) { d ->
            val code = input.text.toString().trim()
            if (code.length != 6) {
                toast("配对码是 6 位数字")
                return@sheet
            }
            d.dismiss()
            discoverByCode(code, host)
        }
        input.requestFocus()
        dlg.window?.setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_STATE_ALWAYS_VISIBLE)
    }

    private fun discoverByCode(code: String, preferHost: String?) {
        CastState.update("正在找电脑…", "在同一 Wi-Fi 下广播查找这台电脑", true)
        Thread({
            val result = LanDiscovery.find(this, code)
            runOnUiThread {
                var list = result.beacons
                if (preferHost != null) {
                    val exact = list.firstOrNull { it.host == preferHost }
                    if (exact != null) list = listOf(exact)
                }
                when {
                    list.isEmpty() && result.denied -> CastState.update(
                        "配对码不对",
                        "对着电脑屏幕重新输一遍；如果刚点过刷新，码已经换了",
                        false,
                    )
                    list.isEmpty() -> CastState.update(
                        "没找到电脑",
                        "确认手机与电脑连的是同一个 Wi-Fi、电脑端「无线配对」页开着，且防火墙放行了本程序",
                        false,
                    )
                    list.size == 1 -> askConfirm(toBeaconInfo(list.first(), code))
                    else -> pickBeacon(list, code)
                }
            }
        }, "lan-discovery").start()
    }

    fun connectTo(device: PairedDevice) {
        CastState.update("正在连接 ${device.name}…", "用记下的配对码直接连", true)
        Thread({
            val ok = runCatching {
                java.net.Socket().use { s ->
                    s.connect(java.net.InetSocketAddress(device.host, device.port), 1500)
                }
                true
            }.getOrDefault(false)
            runOnUiThread {
                if (ok) askConfirm(PairInfo(device.host, device.port, "", device.name, device.code))
                else CastState.update(
                    "连不上 ${device.name}",
                    "电脑端要开着「无线配对」页；换了 Wi-Fi 的话重新扫一次码",
                    false,
                )
            }
        }, "pair-probe").start()
    }

    fun connectToBeacon(beacon: PcBeacon) {
        // 电脑停在配对页时会随广播下发一个两分钟有效的令牌，点一下就能连；
        // 没带令牌（说明你人在电脑前但没开配对页）才退回到输配对码。
        if (beacon.open && beacon.token.isNotBlank()) {
            askConfirm(PairInfo(beacon.host, beacon.port, beacon.token, beacon.name))
            return
        }
        val known = PhonePrefs.of(this).devices().firstOrNull { it.host == beacon.host }
        if (known != null && known.code.isNotBlank()) {
            askConfirm(toBeaconInfo(beacon, known.code))
        } else {
            askPairCode(beacon.host, beacon.name)
        }
    }

    private fun toBeaconInfo(b: PcBeacon, code: String): PairInfo {
        if (!b.verified) toast("连上后再验配对码，输错会提示")
        return PairInfo(b.host, b.port, "", b.name, code)
    }

    private fun pickBeacon(beacons: List<PcBeacon>, code: String) {
        val list = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            for (b in beacons) {
                addView(TextView(this@MainActivity).apply {
                    text = "${b.name}\n${b.host}"
                    setTextColor(Ui.TEXT)
                    textSize = 14f
                    setLineSpacing(Ui.dp(this@MainActivity, 3).toFloat(), 1f)
                    setPadding(Ui.dp(this@MainActivity, 16), Ui.dp(this@MainActivity, 12), Ui.dp(this@MainActivity, 16), Ui.dp(this@MainActivity, 12))
                    background = Ui.ink(this@MainActivity, 0xFF1B212A.toInt(), 12f, 1, Ui.BORDER)
                    setOnClickListener { askConfirm(toBeaconInfo(b, code)) }
                }, LinearLayout.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT
                ).apply { bottomMargin = Ui.dp(this@MainActivity, 8) })
            }
        }
        sheet(
            title = "找到 ${beacons.size} 台电脑",
            message = "点一台开始连接。",
            content = list,
            confirmText = "重输配对码",
        ) { d ->
            d.dismiss()
            askPairCode()
        }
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
        val name = uri.getQueryParameter("n") ?: "电脑"
        return PairInfo(host, port, token, name, "")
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
