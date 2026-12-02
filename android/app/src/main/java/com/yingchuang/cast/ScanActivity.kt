package com.yingchuang.cast

import android.graphics.Color
import android.os.Bundle
import android.view.View
import android.widget.FrameLayout
import android.widget.ImageView
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity
import androidx.core.view.ViewCompat
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.updatePadding
import com.journeyapps.barcodescanner.CaptureManager
import com.journeyapps.barcodescanner.DecoratedBarcodeView

/**
 * 自定义扫码页：全屏相机预览 + 四角取景框 + 扫描线 + 手电筒。
 * 解码、权限、结果回传仍交给 zxing 的 CaptureManager。
 */
class ScanActivity : AppCompatActivity() {

    private lateinit var barcodeView: DecoratedBarcodeView
    private lateinit var overlay: ScanOverlayView
    private lateinit var torchIcon: ImageView
    private lateinit var torchLabel: TextView
    private lateinit var torchButton: FrameLayout
    private lateinit var capture: CaptureManager
    private var torchOn = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        WindowCompat.setDecorFitsSystemWindows(window, false)
        window.statusBarColor = Color.TRANSPARENT
        window.navigationBarColor = Color.TRANSPARENT
        setContentView(R.layout.activity_scan)

        barcodeView = findViewById(R.id.zxing_barcode_scanner)
        overlay = findViewById(R.id.scan_overlay)
        torchButton = findViewById(R.id.btn_torch)
        torchIcon = findViewById(R.id.ic_torch)
        torchLabel = findViewById(R.id.torch_label)

        // 库自带的取景框和提示语都关掉，外观完全由 overlay 负责
        barcodeView.viewFinder.visibility = View.GONE
        barcodeView.statusView.visibility = View.GONE
        barcodeView.setBackgroundColor(Color.BLACK)

        findViewById<View>(R.id.btn_back).setOnClickListener { finish() }
        torchButton.setOnClickListener { toggleTorch() }

        val topBar = findViewById<View>(R.id.top_bar)
        val torchBlock = findViewById<View>(R.id.torch_block)
        ViewCompat.setOnApplyWindowInsetsListener(findViewById(R.id.scan_overlay)) { _, insets ->
            val bars = insets.getInsets(WindowInsetsCompat.Type.systemBars())
            topBar.updatePadding(top = bars.top + dp(6))
            torchBlock.updatePadding(bottom = bars.bottom)
            insets
        }

        capture = CaptureManager(this, barcodeView)
        capture.initializeFromIntent(intent, savedInstanceState)
        capture.setShowMissingCameraPermissionDialog(true, getString(R.string.scan_need_camera))
        capture.decode()
    }

    private fun toggleTorch() {
        torchOn = !torchOn
        if (torchOn) {
            barcodeView.setTorchOn()
        } else {
            barcodeView.setTorchOff()
        }
        torchIcon.setImageResource(if (torchOn) R.drawable.ic_torch_on else R.drawable.ic_torch_off)
        torchLabel.text = getString(if (torchOn) R.string.scan_torch_on else R.string.scan_torch_hint)
        torchButton.setBackgroundResource(
            if (torchOn) R.drawable.bg_torch_active else R.drawable.bg_torch
        )
    }

    override fun onResume() {
        super.onResume()
        capture.onResume()
        overlay.resume()
    }

    override fun onPause() {
        overlay.pause()
        capture.onPause()
        super.onPause()
    }

    override fun onDestroy() {
        capture.onDestroy()
        super.onDestroy()
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        capture.onSaveInstanceState(outState)
    }

    @Deprecated("Deprecated in Java")
    override fun onRequestPermissionsResult(
        requestCode: Int, permissions: Array<out String>, grantResults: IntArray
    ) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        capture.onRequestPermissionsResult(requestCode, permissions, grantResults)
    }

    private fun dp(v: Int): Int = (v * resources.displayMetrics.density).toInt()
}
