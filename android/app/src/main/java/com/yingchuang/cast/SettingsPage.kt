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
        col.addView(Ui.text(act, "设置", 22f, Ui.TEXT, true))
        col.addView(Ui.caption(act, "改完立刻生效；投屏中改画质会重连一次编码器", 12f, Ui.TEXT3).apply {
            setPadding(0, Ui.dp(act, 5), 0, Ui.dp(act, 18))
        })

        // ---------------------------------------------------------- 画质
        col.addView(groupTitle("投屏画质"))
        val q = Ui.card(act, 16, 8)

        q.addView(Ui.row(act, "分辨率", "按手机屏幕长边换算，原生最清晰", Ui.Segmented(
            act, listOf("原生", "1080p", "720p"),
            when (prefs.resolution) {
                "1080p" -> 1
                "720p" -> 2
                else -> 0
            },
        ) { i ->
            prefs.resolution = when (i) {
                1 -> "1080p"
                2 -> "720p"
                else -> "native"
            }
            applyQuality()
        }, padV = 10))

        q.addView(Ui.divider(act))

        q.addView(Ui.row(act, "帧率", "追剧 30 帧够用，游戏/滑动选 60（本机编码器封顶 60）", Ui.Segmented(
            act, listOf("30", "60"), if (prefs.fps >= 60) 1 else 0,
        ) { i ->
            prefs.fps = if (i == 1) 60 else 30
            applyQuality()
        }, padV = 10))

        q.addView(Ui.divider(act))

        val bitrateValue = Ui.text(act, "${prefs.bitrateMbps} Mbps", 13f, Ui.ACCENT, true)
        val bitrateRow = LinearLayout(act).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(0, Ui.dp(act, 12), 0, Ui.dp(act, 6))
        }
        val btHead = LinearLayout(act).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        btHead.addView(Ui.text(act, "码率", 14.5f, Ui.TEXT), LinearLayout.LayoutParams(
            0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f
        ))
        btHead.addView(bitrateValue)
        bitrateRow.addView(btHead)
        bitrateRow.addView(Ui.caption(act, "越高越清晰，也越吃 Wi-Fi；8～20 是稳的区间", 11f, Ui.TEXT3).apply {
            setPadding(0, Ui.dp(act, 3), 0, Ui.dp(act, 8))
        })
        val bar = seek(prefs.bitrateMbps.coerceIn(2, 50), 2, 50) { v ->
            prefs.bitrateMbps = v
            bitrateValue.text = "$v Mbps"
        }
        bar.setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
            override fun onProgressChanged(sb: SeekBar?, progress: Int, fromUser: Boolean) {
                if (fromUser) bitrateValue.text = "${progress + 2} Mbps"
            }

            override fun onStartTrackingTouch(sb: SeekBar?) {}
            override fun onStopTrackingTouch(sb: SeekBar?) {
                prefs.bitrateMbps = (sb?.progress ?: 0) + 2
                applyQuality()
            }
        })
        bitrateRow.addView(bar, LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT
        ))
        q.addView(bitrateRow)

        q.addView(Ui.divider(act))

        q.addView(Ui.row(act, "编码器", "H.265 同画质省一半带宽，老机器用 H.264", Ui.Segmented(
            act, listOf("H.264", "H.265"), if (prefs.codec == "h265") 1 else 0,
        ) { i ->
            prefs.codec = if (i == 1) "h265" else "h264"
            applyQuality()
        }, padV = 10))

        col.addView(q)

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

        col.addView(Ui.caption(
            act,
            "电脑端的画笔标注、录屏、水印、进度拖动都在电脑上操作，手机端不重复提供。",
            11.5f, 0xFF4E5766.toInt(),
        ).apply { setPadding(0, Ui.dp(act, 18), 0, 0) })
    }

    private fun applyQuality() {
        CastService.instance?.applyLocalPrefs()
        if (CastState.active) act.toast("画质已应用，画面会闪一下") else act.toast("已保存，下次投屏生效")
    }

    private fun groupTitle(s: String): TextView = Ui.text(act, s, 12.5f, Ui.TEXT3, true).apply {
        setPadding(0, Ui.dp(act, 20), 0, Ui.dp(act, 8))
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
                intArrayOf(0x66E4A254, 0x33FFFFFF),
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
