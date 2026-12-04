package com.yingchuang.cast

import android.content.Context
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.inputmethodservice.InputMethodService
import android.text.InputType
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.view.inputmethod.EditorInfo
import android.view.inputmethod.InputConnection
import android.view.inputmethod.InputMethodManager
import android.widget.FrameLayout
import android.widget.LinearLayout
import org.json.JSONObject
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicReference

/**
 * 电脑输入的落点。
 *
 * 它不是一个会画整块键盘的输入法：只提供一条很矮的接管提示条，
 * 用户在任意 App 点中输入框后，系统把当前 InputConnection 交给它，
 * 电脑端再通过 CastService / BridgeService 把上屏文字或退格、回车送进来。
 */
class MirrorImeService : InputMethodService() {

    companion object {
        @Volatile
        var instance: MirrorImeService? = null
            private set
    }

    private val main = Handler(Looper.getMainLooper())

    @Volatile
    var hasTarget = false
        private set

    @Volatile
    var targetIsPassword = false
        private set

    @Volatile
    var targetPackage = ""
        private set

    private var editorInfo: EditorInfo? = null

    override fun onCreate() {
        super.onCreate()
        instance = this
    }

    override fun onDestroy() {
        clearTarget()
        if (instance === this) instance = null
        super.onDestroy()
    }

    override fun onCreateInputView(): View {
        val ctx = this
        val root = FrameLayout(ctx).apply {
            setBackgroundColor(Ui.BG)
            setPadding(Ui.dp(ctx, 8), Ui.dp(ctx, 6), Ui.dp(ctx, 8), Ui.dp(ctx, 8))
        }
        val bar = LinearLayout(ctx).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = Ui.ink(ctx, Ui.SURFACE, 13f, 1, Ui.BORDER)
            setPadding(Ui.dp(ctx, 12), Ui.dp(ctx, 7), Ui.dp(ctx, 7), Ui.dp(ctx, 7))
        }

        val col = LinearLayout(ctx).apply { orientation = LinearLayout.VERTICAL }
        col.addView(Ui.text(ctx, "电脑输入已接管", 13f, Ui.TEXT, true))
        col.addView(Ui.caption(ctx, "在电脑上打字，字会直接出现在这个输入框", 10.5f, Ui.TEXT3).apply {
            setPadding(0, Ui.dp(ctx, 2), 0, 0)
        })
        bar.addView(col, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))

        val switch = Ui.ghost(ctx, "切换键盘", 34).apply {
            layoutParams = LinearLayout.LayoutParams(Ui.dp(ctx, 78), Ui.dp(ctx, 34))
            setOnClickListener { showKeyboardPicker() }
        }
        bar.addView(switch)

        root.addView(bar, FrameLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT,
            ViewGroup.LayoutParams.WRAP_CONTENT,
        ).apply { gravity = Gravity.BOTTOM })
        return root
    }

    override fun onEvaluateInputViewShown(): Boolean = true

    override fun onStartInput(attribute: EditorInfo?, restarting: Boolean) {
        super.onStartInput(attribute, restarting)
        bindTarget(attribute)
    }

    override fun onStartInputView(info: EditorInfo?, restarting: Boolean) {
        super.onStartInputView(info, restarting)
        bindTarget(info)
    }

    override fun onFinishInput() {
        clearTarget()
        super.onFinishInput()
    }

    private fun bindTarget(info: EditorInfo?) {
        editorInfo = info
        targetPackage = info?.packageName.orEmpty()
        targetIsPassword = isPassword(info)
        hasTarget = currentInputConnection != null
    }

    private fun clearTarget() {
        editorInfo = null
        targetPackage = ""
        targetIsPassword = false
        hasTarget = false
    }

    private fun showKeyboardPicker() {
        runCatching {
            (getSystemService(Context.INPUT_METHOD_SERVICE) as InputMethodManager)
                .showInputMethodPicker()
        }
    }

    /** 给 PhoneControls 调用的统一入口；返回给电脑端的回执。 */
    fun handleRemote(op: String, text: String, count: Int): JSONObject {
        return onMain { commitOnMain(op, text, count) }
            ?: result(false, "ime-timeout", "输入法没有响应")
    }

    private fun commitOnMain(op: String, text: String, count: Int): JSONObject {
        val ic = currentInputConnection
            ?: return result(false, "no-target", "手机上没有正在输入的输入框")
        if (targetIsPassword || isPassword(editorInfo)) {
            return result(false, "password", "密码输入框不允许电脑输入")
        }
        return try {
            when (op) {
                "text" -> {
                    if (text.isNotEmpty()) ic.commitText(text, 1)
                    result(true)
                }
                "delete", "backspace" -> {
                    deleteBeforeCursor(ic, if (op == "backspace") 1 else count)
                    result(true)
                }
                "enter" -> {
                    if (!sendDefaultEditorAction(true)) ic.commitText("\n", 1)
                    result(true)
                }
                else -> result(false, "bad-op", "不认识的输入操作")
            }
        } catch (e: Exception) {
            result(false, "ime-error", e.message ?: "输入法写入失败")
        }
    }

    private fun deleteBeforeCursor(ic: InputConnection, count: Int) {
        // 有选区时一次删掉整段选中内容；否则按字符退格。
        val selected = runCatching { ic.getSelectedText(0) }.getOrNull()
        if (!selected.isNullOrEmpty()) {
            ic.commitText("", 1)
            return
        }
        repeat(count.coerceIn(1, 64)) {
            val ok = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.N) {
                ic.deleteSurroundingTextInCodePoints(1, 0)
            } else {
                ic.deleteSurroundingText(1, 0)
            }
            if (!ok) return
        }
    }

    private fun isPassword(info: EditorInfo?): Boolean {
        val type = info?.inputType ?: return false
        val cls = type and InputType.TYPE_MASK_CLASS
        val variation = type and InputType.TYPE_MASK_VARIATION
        return when (cls) {
            InputType.TYPE_CLASS_TEXT -> variation == InputType.TYPE_TEXT_VARIATION_PASSWORD ||
                variation == InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD ||
                variation == InputType.TYPE_TEXT_VARIATION_WEB_PASSWORD
            InputType.TYPE_CLASS_NUMBER -> variation == InputType.TYPE_NUMBER_VARIATION_PASSWORD
            else -> false
        }
    }

    private fun result(ok: Boolean, err: String = "", msg: String = ""): JSONObject =
        JSONObject().put("ok", ok).apply {
            if (err.isNotEmpty()) put("err", err)
            if (msg.isNotEmpty()) put("msg", msg)
        }

    private fun <T : Any> onMain(block: () -> T): T? {
        if (Looper.myLooper() == Looper.getMainLooper()) return block()
        val ref = AtomicReference<T>()
        val latch = CountDownLatch(1)
        main.post {
            try {
                ref.set(block())
            } finally {
                latch.countDown()
            }
        }
        return if (latch.await(1, TimeUnit.SECONDS)) ref.get() else null
    }
}
