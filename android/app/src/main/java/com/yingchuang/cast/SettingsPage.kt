package com.yingchuang.cast

import android.content.Intent
import android.content.res.ColorStateList
import android.net.Uri
import android.provider.Settings
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.widget.LinearLayout
import android.widget.SeekBar
import android.widget.TextView
import androidx.appcompat.widget.SwitchCompat

/** 设置页：只放手机侧真正生效的项。电脑端的画笔、录屏、水印不在这里。 */
class SettingsPage(act: MainActivity) : TabPage(act) {

    private val prefs = PhonePrefs.of(act)

    override val view: View = act.scrollPage { col ->
        col.addView(Ui.text(act, "偏好设置", 22f, Ui.TEXT, true))
        col.addView(Ui.caption(act, "按你的使用习惯调整", 12f, Ui.TEXT3).apply {
            setPadding(0, Ui.dp(act, 5), 0, Ui.dp(act, 18))
        })

        // ---------------------------------------------------------- 投屏参数入口
        val qualitySummary = when (prefs.resolution) {
            "4k" -> "4K"
            "1080p" -> "1080p"
            "720p" -> "720p"
            else -> "原生"
        } + " · ${prefs.fps}fps · ${prefs.bitrateMbps} Mbps"
        val paramRow = Ui.row(
            act, "投屏参数", qualitySummary, IconView(act, "chevron", 16, Ui.TEXT3),
        ).apply {
            isClickable = true
            setOnClickListener { act.openPage("params") }
        }
        col.addView(Ui.card(act, 16, 6).apply { addView(paramRow) })

        // ---------------------------------------------------------- 相机（拍照）
        col.addView(groupTitle("相机"))
        val cam = Ui.card(act, 16, 8)

        cam.addView(Ui.row(
            act, "拍照分辨率", "4K 适合拍文档/风景；1080p 更省空间",
            Ui.Segmented(
                act, listOf("4K", "1080p"), if (prefs.cameraPhoto4k) 0 else 1,
            ) { i ->
                prefs.cameraPhoto4k = i == 0
                applyCameraQuality()
            }, padV = 10,
        ))

        cam.addView(Ui.divider(act))

        cam.addView(Ui.row(
            act, "拍照画质", "高画质保留更多细节；标准文件更小",
            Ui.Segmented(
                act, listOf("高画质", "标准"), if (prefs.cameraPhotoQuality >= 100) 0 else 1,
            ) { i ->
                prefs.cameraPhotoQuality = if (i == 0) 100 else 95
                applyCameraQuality()
            }, padV = 10,
        ))

        cam.addView(Ui.divider(act))

        cam.addView(Ui.row(
            act, "取景清晰度", "1080p 更稳；4K 更清晰，部分机型会发热",
            Ui.Segmented(
                act, listOf("1080p", "4K"), if (prefs.cameraPreview4k) 1 else 0,
            ) { i ->
                prefs.cameraPreview4k = i == 1
                applyCameraQuality()
            }, padV = 10,
        ))

        col.addView(cam)

        // ---------------------------------------------------------- 声音
        col.addView(groupTitle("声音"))
        val sound = Ui.card(act, 16, 6)
        sound.addView(Ui.row(
            act, "投屏时手机静音", "声音照常送到电脑，断开投屏后自动恢复原来的音量",
            switch(prefs.mutePhoneOnCast) { on ->
                prefs.mutePhoneOnCast = on
                act.toast(if (on) "投屏时手机会静音，断开自动恢复" else "投屏时手机照常出声")
            },
        ))
        col.addView(sound)

        // ---------------------------------------------------------- 交互
        col.addView(groupTitle("操作手感"))
        val touch = Ui.card(act, 16, 6)
        val sensValue = Ui.text(act, "${prefs.touchSensitivity}/10", 12.5f, Ui.TEXT2)
        val sensBox = LinearLayout(act).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(0, Ui.dp(act, 13), 0, Ui.dp(act, 6))
        }
        val sh = LinearLayout(act).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        sh.addView(Ui.text(act, "反向控制灵敏度", 14.5f, Ui.TEXT), LinearLayout.LayoutParams(
            0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f
        ))
        sh.addView(sensValue)
        sensBox.addView(sh)
        sensBox.addView(Ui.caption(act, "调高后鼠标小位移就能滑很远，调低更稳", 11f, Ui.TEXT3).apply {
            setPadding(0, Ui.dp(act, 3), 0, Ui.dp(act, 8))
        })
        val sensBar = seek(prefs.touchSensitivity, 1, 10) { v ->
            prefs.touchSensitivity = v
            sensValue.text = "$v/10"
        }
        sensBar.setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
            override fun onProgressChanged(sb: SeekBar?, progress: Int, fromUser: Boolean) {
                if (fromUser) sensValue.text = "${progress + 1}/10"
            }

            override fun onStartTrackingTouch(sb: SeekBar?) {}
            override fun onStopTrackingTouch(sb: SeekBar?) {
                prefs.touchSensitivity = (sb?.progress ?: 0) + 1
            }
        })
        sensBox.addView(sensBar)
        touch.addView(sensBox)
        touch.addView(Ui.divider(act))
        touch.addView(Ui.row(
            act, "断线自动重连", "Wi-Fi 抖一下自动接回来，不用重新扫码",
            switch(prefs.autoReconnect) { prefs.autoReconnect = it },
        ))
        touch.addView(Ui.divider(act))
        touch.addView(Ui.row(
            act, "投屏时允许手机熄屏", "关掉会一直保持亮屏，看片时更省电就打开",
            switch(prefs.allowScreenOff) { on ->
                prefs.allowScreenOff = on
                if (!on) act.window.addFlags(android.view.WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
            },
        ))
        col.addView(touch)

        // ---------------------------------------------------------- 显示
        col.addView(groupTitle("显示与性能"))
        val disp = Ui.card(act, 16, 6)
        disp.addView(Ui.row(
            act, "投屏悬浮控件", "在任何界面都能横竖屏、截图、停止",
            switch(prefs.floatWidget) { on ->
                prefs.floatWidget = on
                if (on) {
                    if (!Settings.canDrawOverlays(act)) {
                        runCatching {
                            act.startActivity(
                                Intent(
                                    Settings.ACTION_MANAGE_OVERLAY_PERMISSION,
                                    Uri.parse("package:${act.packageName}"),
                                )
                            )
                        }
                        act.toast("允许「MirrorDeck」显示在其他应用上层")
                    } else if (CastState.active) {
                        FloatService.show(act)
                    }
                } else {
                    FloatService.hide(act)
                }
            },
        ))
        disp.addView(Ui.divider(act))
        disp.addView(Ui.row(
            act, "硬件编解码", "优先用手机硬编；关掉走软编，少数机型更稳",
            switch(prefs.hardwareCodec) { prefs.hardwareCodec = it },
        ))
        col.addView(disp)

        col.addView(groupTitle("支持"))
        val support = Ui.card(act, 16, 4)
        support.addView(linkRow("help", "权限与帮助", "无障碍、通知使用权、常见问题") {
            act.openPage("help")
        })
        support.addView(Ui.divider(act))
        support.addView(linkRow("info", "关于与帮助", "版本、使用帮助、隐私政策") {
            act.openPage("about")
        })
        col.addView(support)

        col.addView(Ui.caption(
            act,
            "电脑端的画笔标注、录屏、水印、进度拖动都在电脑上操作，手机端不重复提供。",
            11.5f, 0xFF4E5766.toInt(),
        ).apply { setPadding(0, Ui.dp(act, 18), 0, 0) })
    }

    private fun applyCameraQuality() {
        act.toast("相机参数已保存，重新进入相机页生效")
    }

    private fun groupTitle(s: String): TextView = Ui.text(act, s, 12.5f, Ui.TEXT3, true).apply {
        setPadding(0, Ui.dp(act, 20), 0, Ui.dp(act, 8))
    }

    private fun linkRow(icon: String, title: String, sub: String, onClick: () -> Unit): LinearLayout {
        val row = LinearLayout(act).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(0, Ui.dp(act, 12), 0, Ui.dp(act, 12))
            isClickable = true
            setOnClickListener { onClick() }
        }
        row.addView(IconView(act, icon, 18, Ui.TEXT2), LinearLayout.LayoutParams(
            Ui.dp(act, 18), Ui.dp(act, 18)
        ).apply { rightMargin = Ui.dp(act, 12) })
        val c = LinearLayout(act).apply { orientation = LinearLayout.VERTICAL }
        c.addView(Ui.text(act, title, 14f, Ui.TEXT))
        c.addView(Ui.caption(act, sub, 11f, Ui.TEXT3).apply {
            setPadding(0, Ui.dp(act, 3), 0, 0)
        })
        row.addView(c, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        row.addView(IconView(act, "chevron", 14, Ui.TEXT3))
        return row
    }

    private fun switch(checked: Boolean, onChange: (Boolean) -> Unit): SwitchCompat =
        SwitchCompat(act).apply {
            isChecked = checked
            thumbTintList = ColorStateList(
                arrayOf(intArrayOf(android.R.attr.state_checked), intArrayOf()),
                intArrayOf(Ui.ACCENT, 0xFF7A8492.toInt()),
            )
            trackTintList = ColorStateList(
                arrayOf(intArrayOf(android.R.attr.state_checked), intArrayOf()),
                intArrayOf(0x665FC7D6, 0x33FFFFFF),
            )
            setOnCheckedChangeListener { _, on -> onChange(on) }
        }

    private fun seek(progress: Int, min: Int, max: Int, onChange: (Int) -> Unit): SeekBar =
        SeekBar(act).apply {
            this.max = max - min
            this.progress = (progress - min).coerceIn(0, max - min)
            progressTintList = ColorStateList.valueOf(Ui.ACCENT)
            thumbTintList = ColorStateList.valueOf(Ui.ACCENT)
            progressBackgroundTintList = ColorStateList.valueOf(0xFF2A323D.toInt())
            setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
                override fun onProgressChanged(sb: SeekBar?, p: Int, fromUser: Boolean) {}
                override fun onStartTrackingTouch(sb: SeekBar?) {}
                override fun onStopTrackingTouch(sb: SeekBar?) {}
            })
        }

    override fun onShow() {}
    override fun onTick() {}
}
