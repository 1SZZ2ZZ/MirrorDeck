package com.yingchuang.cast

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.provider.Settings
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.TextView
import java.net.Inet4Address
import java.net.NetworkInterface

/** 权限与帮助：已配对设备、权限状态、常见问题、反馈。 */
class MinePage(act: MainActivity) : TabPage(act) {

    private lateinit var deviceList: LinearLayout
    private lateinit var healthHost: LinearLayout

    override val view: View = act.scrollPage { col ->
        val head = LinearLayout(act).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        val back = IconView(act, "chevron", 20, Ui.TEXT2).apply {
            rotation = 180f
            isClickable = true
            setOnClickListener { act.openPage("settings") }
        }
        head.addView(back, LinearLayout.LayoutParams(Ui.dp(act, 28), Ui.dp(act, 28)))
        head.addView(Ui.text(act, "权限与帮助", 22f, Ui.TEXT, true), LinearLayout.LayoutParams(
            0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f
        ).apply { leftMargin = Ui.dp(act, 8) })
        col.addView(head)
        col.addView(Ui.caption(act, versionLine(), 12f, Ui.TEXT3).apply {
            setPadding(0, Ui.dp(act, 5), 0, Ui.dp(act, 18))
        })

        col.addView(groupTitle("已配对的电脑"))
        val devCard = Ui.card(act, 16, 6)
        deviceList = LinearLayout(act).apply { orientation = LinearLayout.VERTICAL }
        devCard.addView(deviceList)
        col.addView(devCard)

        col.addView(groupTitle("连接与权限"))
        val health = Ui.card(act, 16, 2)
        healthHost = LinearLayout(act).apply { orientation = LinearLayout.VERTICAL }
        health.addView(healthHost)
        col.addView(health)

        col.addView(groupTitle("常见问题"))
        val faq = Ui.card(act, 16, 2)
        faq.addView(faqRow(
            "搜不到电脑",
            "手机和电脑要连同一个 Wi-Fi；电脑首次运行要在防火墙弹窗里点「允许」。如果路由器开了「AP 隔离」，改成扫码连接。",
        ))
        faq.addView(Ui.divider(act))
        faq.addView(faqRow(
            "短信、相册是空的",
            "先确认两项权限都给了：短信读取、照片和视频。给完权限后回到MirrorDeck，重新进一次「短信」或「相册」就会加载。",
        ))
        faq.addView(Ui.divider(act))
        faq.addView(faqRow(
            "反向控制点不动",
            "需要在系统「无障碍」里打开「MirrorDeck」，并且投屏保持连接。只连了投屏没开无障碍时，手机只能看不能控。",
        ))
        faq.addView(Ui.divider(act))
        faq.addView(faqRow(
            "画面卡、延迟高",
            "尽量连 5GHz 频段，别在投屏时同时传大文件；电脑端把码率调低一档，或把画面窗口缩小。",
        ))
        col.addView(faq)

        col.addView(groupTitle("帮助与支持"))
        val help = Ui.card(act, 16, 2)
        help.addView(linkRow("help", "新手引导", "第一次用，看这四步") { showGuide() })
        help.addView(Ui.divider(act))
        help.addView(linkRow("info", "问题反馈", "把版本和机型一起带上，好定位") { feedback() })
        help.addView(Ui.divider(act))
        help.addView(linkRow("monitor", "电脑端下载与说明", "电脑上装同一个版本的「MirrorDeck」") {
            act.toast("电脑端和手机端装同一个版本就行，版本号在「关于」里能对")
        })
        col.addView(help)

        col.addView(groupTitle("关于"))
        val about = Ui.card(act, 16, 4)
        about.addView(infoRow("版本", versionName()))
        about.addView(Ui.divider(act))
        about.addView(infoRow("本机地址", localIp()))
        about.addView(Ui.divider(act))
        about.addView(infoRow("系统", "Android ${Build.VERSION.RELEASE} · API ${Build.VERSION.SDK_INT}"))
        about.addView(Ui.divider(act))
        about.addView(infoRow("协议", "MirrorDeck Link v1 · 局域网直连，不经过中转服务器"))
        about.addView(Ui.divider(act))
        about.addView(infoRow("隐私", "画面、声音、文件只在你的手机和电脑之间流动"))
        col.addView(about)

        col.addView(Ui.caption(
            act,
            "MirrorDeck · 一台手机配一台电脑，数据不出局域网。",
            11.5f, 0xFF4E5766.toInt(),
        ).apply { setPadding(0, Ui.dp(act, 18), 0, 0) })
    }

    private fun groupTitle(s: String): TextView = Ui.text(act, s, 12.5f, Ui.TEXT3, true).apply {
        setPadding(0, Ui.dp(act, 20), 0, Ui.dp(act, 8))
    }

    private fun versionName(): String = runCatching {
        act.packageManager.getPackageInfo(act.packageName, 0).versionName ?: "1.4.0"
    }.getOrDefault("1.4.0")

    private fun versionLine(): String = "MirrorDeck ${versionName()} · ${Build.MANUFACTURER} ${Build.MODEL}"

    private fun infoRow(title: String, value: String): LinearLayout =
        LinearLayout(act).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(0, Ui.dp(act, 12), 0, Ui.dp(act, 12))
            addView(Ui.text(act, title, 13f, Ui.TEXT2))
            addView(Ui.text(act, value, 12.5f, Ui.TEXT3).apply {
                setPadding(0, Ui.dp(act, 4), 0, 0)
                setLineSpacing(Ui.dp(act, 3).toFloat(), 1f)
            })
        }

    private fun linkRow(icon: String, title: String, sub: String, onClick: () -> Unit): LinearLayout =
        LinearLayout(act).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(0, Ui.dp(act, 14), 0, Ui.dp(act, 14))
            isClickable = true
            setOnClickListener { onClick() }
            addView(IconView(act, icon, 18, Ui.TEXT2), LinearLayout.LayoutParams(
                Ui.dp(act, 18), Ui.dp(act, 18)
            ).apply { rightMargin = Ui.dp(act, 12) })
            val c = LinearLayout(act).apply { orientation = LinearLayout.VERTICAL }
            c.addView(Ui.text(act, title, 14f, Ui.TEXT))
            c.addView(Ui.caption(act, sub, 11.5f, Ui.TEXT3).apply {
                setPadding(0, Ui.dp(act, 3), 0, 0)
            })
            addView(c, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
            addView(IconView(act, "chevron", 14, Ui.TEXT3))
        }

    // ------------------------------------------------------------------ 设备列表
    override fun onShow() {
        renderDevices()
        renderHealth()
    }

    override fun onTick() {}

    private fun renderDevices() {
        deviceList.removeAllViews()
        val devices = PhonePrefs.of(act).devices()
        if (devices.isEmpty()) {
            deviceList.addView(Ui.caption(
                act, "还没有配对过的电脑。连上第一台后，这里会出现它，下次点一下就能连。",
                12f, Ui.TEXT3,
            ).apply { setPadding(0, Ui.dp(act, 12), 0, Ui.dp(act, 12)) })
            return
        }
        for ((i, d) in devices.withIndex()) {
            val row = LinearLayout(act).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                setPadding(0, Ui.dp(act, 13), 0, Ui.dp(act, 13))
                isClickable = true
                setOnClickListener { act.connectTo(d) }
            }
            row.addView(IconView(act, "monitor", 20, Ui.TEXT2), LinearLayout.LayoutParams(
                Ui.dp(act, 20), Ui.dp(act, 20)
            ).apply { rightMargin = Ui.dp(act, 12) })
            val c = LinearLayout(act).apply { orientation = LinearLayout.VERTICAL }
            c.addView(Ui.text(act, d.name, 14f, Ui.TEXT))
            c.addView(Ui.text(act, "${d.host}:${d.port}", 11f, Ui.TEXT3).apply {
                setPadding(0, Ui.dp(act, 2), 0, 0)
            })
            row.addView(c, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
            val more = IconView(act, "more", 18, Ui.TEXT3).apply {
                isClickable = true
                setOnClickListener { deviceMenu(d) }
            }
            row.addView(more)
            deviceList.addView(row)
            if (i != devices.lastIndex) deviceList.addView(Ui.divider(act))
        }
    }

    private fun deviceMenu(d: PairedDevice) {
        val box = LinearLayout(act).apply {
            orientation = LinearLayout.VERTICAL
            addView(actionItem("连接这台电脑") {
                act.connectTo(d)
            })
            addView(actionItem("重命名") { rename(d) })
            addView(actionItem("删除") {
                PhonePrefs.of(act).forget(d.host)
                renderDevices()
                act.toast("已删除「${d.name}」")
            })
        }
        act.sheet(
            title = d.name,
            message = "同一台电脑只保留一条记录。",
            content = box,
            confirmText = "关闭",
        ) { it.dismiss() }
    }

    private fun actionItem(text: String, onClick: () -> Unit): TextView = Ui.text(act, text, 14f, Ui.TEXT).apply {
        setPadding(Ui.dp(act, 4), Ui.dp(act, 13), Ui.dp(act, 4), Ui.dp(act, 13))
        isClickable = true
        setOnClickListener { onClick() }
    }

    private fun rename(d: PairedDevice) {
        val input = EditText(act).apply {
            setText(d.name)
            setTextColor(Ui.TEXT)
            textSize = 16f
            setSelection(text.length)
            background = Ui.ink(act, 0xFF0F1319.toInt(), 12f, 1, 0xFF333C48.toInt())
            setPadding(Ui.dp(act, 14), Ui.dp(act, 12), Ui.dp(act, 14), Ui.dp(act, 12))
        }
        act.sheet(
            title = "重命名",
            message = "只改手机上显示的名字，不影响连接。",
            content = input,
            confirmText = "保存",
        ) { dlg ->
            val name = input.text.toString().trim().ifBlank { d.name }
            PhonePrefs.of(act).rename(d.host, name)
            dlg.dismiss()
            renderDevices()
        }
    }

    // ------------------------------------------------------------------ 权限体检
    private fun renderHealth() {
        healthHost.removeAllViews()
        val rows = listOf(
            HealthRow("无障碍 · 反向控制", "用来在电脑上点手机", hasAccessibility()) { openAccessibility() },
            HealthRow("相机 · 手电筒", "电脑上开关手机手电筒", granted(android.Manifest.permission.CAMERA)) {
                PermissionActivity.requestCamera(act)
            },
            HealthRow("勿扰权限", "电脑上开关勿扰", dndAccess()) { openPanel("dnd") },
            HealthRow("通知使用权", "读播放进度、跳转通知设置", notifAccess()) { openPanel("notif") },
            HealthRow("短信读取", "同步会话和验证码", granted(android.Manifest.permission.READ_SMS)) { openAppDetail() },
            HealthRow("照片和视频", "读取相册缩略图", granted(mediaPermission())) { openAppDetail() },
            HealthRow("通知", "投屏时显示控制条", notificationsOn()) { openAppDetail() },
            HealthRow(
                "后台待命",
                "App 不用打开，电脑也能控制手机",
                BridgeService.running && batteryOk()
            ) {
                if (!BridgeService.running) {
                    BridgeService.start(act)
                    act.toast("后台待命已开启")
                } else {
                    requestBattery()
                }
            },
        )
        for ((i, r) in rows.withIndex()) {
            healthHost.addView(healthRow(r.label, r.sub, r.on, r.jump))
            if (i != rows.lastIndex) healthHost.addView(Ui.divider(act))
        }
    }

    private class HealthRow(
        val label: String,
        val sub: String,
        val on: Boolean,
        val jump: () -> Unit,
    )

    private fun healthRow(label: String, sub: String, on: Boolean, jump: () -> Unit): LinearLayout =
        LinearLayout(act).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(0, Ui.dp(act, 12), 0, Ui.dp(act, 12))
            isClickable = true
            setOnClickListener { jump() }
            val c = LinearLayout(act).apply { orientation = LinearLayout.VERTICAL }
            c.addView(Ui.text(act, label, 13.5f, Ui.TEXT))
            c.addView(Ui.caption(act, sub, 11.5f, Ui.TEXT3).apply {
                setPadding(0, Ui.dp(act, 3), 0, 0)
            })
            addView(c, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
            addView(Ui.tag(act, if (on) "已开启" else "去开启", if (on) Ui.OK else Ui.WARN))
            addView(IconView(act, "chevron", 13, Ui.TEXT3), LinearLayout.LayoutParams(
                Ui.dp(act, 13), Ui.dp(act, 13)
            ).apply { leftMargin = Ui.dp(act, 8) })
        }

    private fun granted(p: String): Boolean =
        act.checkSelfPermission(p) == android.content.pm.PackageManager.PERMISSION_GRANTED

    private fun mediaPermission(): String =
        if (Build.VERSION.SDK_INT >= 33) android.Manifest.permission.READ_MEDIA_IMAGES
        else android.Manifest.permission.READ_EXTERNAL_STORAGE

    private fun notificationsOn(): Boolean =
        if (Build.VERSION.SDK_INT >= 33) granted("android.permission.POST_NOTIFICATIONS") else true

    private fun dndAccess(): Boolean = runCatching {
        val nm = act.getSystemService(Context.NOTIFICATION_SERVICE) as android.app.NotificationManager
        nm.isNotificationPolicyAccessGranted
    }.getOrDefault(false)

    private fun notifAccess(): Boolean {
        val flat = Settings.Secure.getString(act.contentResolver, "enabled_notification_listeners") ?: ""
        return flat.split(':').any { it.contains(act.packageName) }
    }

    private fun openPanel(panel: String) {
        if (!PhoneControls.openPanel(act, panel)) act.toast("打开系统设置失败")
    }

    private fun batteryOk(): Boolean = runCatching {
        val pm = act.getSystemService(Context.POWER_SERVICE) as android.os.PowerManager
        pm.isIgnoringBatteryOptimizations(act.packageName)
    }.getOrDefault(false)

    /** 国产 ROM 不进「电池不优化」名单，后台待命活不过几分钟。 */
    private fun requestBattery() {
        runCatching {
            act.startActivity(
                Intent(
                    Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS,
                    Uri.parse("package:${act.packageName}")
                )
            )
        }.onFailure { openAppDetail() }
    }

    private fun hasAccessibility(): Boolean = runCatching {
        val on = Settings.Secure.getString(
            act.contentResolver, Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES
        ) ?: ""
        on.split(':').any { it.startsWith(act.packageName) }
    }.getOrDefault(false)

    private fun openAccessibility() {
        runCatching { act.startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)) }
            .onFailure { act.toast("请手动进入「设置 → 无障碍」") }
    }

    private fun openAppDetail() {
        runCatching {
            act.startActivity(
                Intent(
                    Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                    Uri.parse("package:${act.packageName}")
                )
            )
        }.onFailure { act.toast("打开应用设置失败") }
    }

    /** 手机在局域网里的 IPv4，展示给用户排查用。 */
    private fun localIp(): String = runCatching {
        val all = NetworkInterface.getNetworkInterfaces().toList()
            .filter { runCatching { it.isUp && !it.isLoopback }.getOrDefault(false) }
        // Wi-Fi 优先，没有 Wi-Fi 才退回移动网络
        val wifi = all.filter { it.name.startsWith("wlan") }
        (if (wifi.isNotEmpty()) wifi else all)
            .flatMap { it.inetAddresses.toList() }
            .firstOrNull { it is Inet4Address && !it.isLoopbackAddress }
            ?.hostAddress
    }.getOrNull() ?: "未连 Wi-Fi"

    private fun faqRow(q: String, a: String): LinearLayout {
        val wrap = LinearLayout(act).apply {
            orientation = LinearLayout.VERTICAL
            isClickable = true
            setPadding(0, Ui.dp(act, 12), 0, Ui.dp(act, 12))
        }
        val head = LinearLayout(act).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        head.addView(Ui.text(act, q, 13.5f, Ui.TEXT), LinearLayout.LayoutParams(
            0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f
        ))
        val arrow = IconView(act, "chevron", 13, Ui.TEXT3)
        head.addView(arrow)
        wrap.addView(head)
        val body = Ui.caption(act, a, 12f, Ui.TEXT3).apply {
            setPadding(0, Ui.dp(act, 6), Ui.dp(act, 10), 0)
            setLineSpacing(Ui.dp(act, 3).toFloat(), 1f)
            visibility = View.GONE
        }
        wrap.addView(body)
        wrap.setOnClickListener {
            val open = body.visibility != View.VISIBLE
            body.visibility = if (open) View.VISIBLE else View.GONE
            arrow.animate().rotation(if (open) 90f else 0f).setDuration(140).start()
        }
        return wrap
    }

    // ------------------------------------------------------------------ 引导 / 反馈
    fun showGuide() {
        val body = LinearLayout(act).apply {
            orientation = LinearLayout.VERTICAL
            for ((i, pair) in listOf(
                "电脑上打开「MirrorDeck」→「配对」，屏幕会出现二维码",
                "手机点「扫码连接电脑」，或在「附近的电脑」里点这台电脑",
                "系统问录屏权限时点「立即开始」，电脑上就出现手机画面",
                "拉下通知栏或点悬浮控件，可以暂停、截图、横竖屏、结束投屏",
            ).withIndex()) {
                addView(Ui.caption(act, "${i + 1}. ${pair}", 12.5f, Ui.TEXT2).apply {
                    setPadding(0, Ui.dp(act, 8), 0, 0)
                    setLineSpacing(Ui.dp(act, 3).toFloat(), 1f)
                })
            }
        }
        act.sheet(
            title = "第一次用",
            message = "手机和电脑要连同一个 Wi-Fi；电脑端防火墙要放行MirrorDeck。",
            content = body,
            confirmText = "知道了",
        ) { it.dismiss() }
    }

    private fun feedback() {
        val info = buildString {
            appendLine("MirrorDeck ${versionName()}")
            appendLine("机型：${Build.MANUFACTURER} ${Build.MODEL}")
            appendLine("系统：Android ${Build.VERSION.RELEASE}（API ${Build.VERSION.SDK_INT}）")
            appendLine("状态：${CastState.status} / ${CastState.detail}")
            appendLine("分辨率：${CastState.width}×${CastState.height} · ${CastState.fps}fps · ${CastState.latencyMs}ms")
        }
        val cm = act.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
        cm.setPrimaryClip(ClipData.newPlainText("MirrorDeck诊断信息", info))
        act.toast("诊断信息已复制，粘贴到反馈里即可")
    }
}
