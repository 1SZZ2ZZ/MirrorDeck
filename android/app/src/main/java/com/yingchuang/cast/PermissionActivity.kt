package com.yingchuang.cast

import android.Manifest
import android.app.Activity
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Bundle
import android.widget.Toast

/**
 * 一个透明的授权页：电脑端点「手电筒」时，手机不在前台也能把系统授权框弹出来。
 * 只申请相机（闪光灯），结果由下一次状态查询带回电脑。
 */
class PermissionActivity : Activity() {

    companion object {
        fun requestCamera(ctx: Context) {
            runCatching {
                ctx.startActivity(
                    Intent(ctx, PermissionActivity::class.java)
                        .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP)
                )
            }
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) {
            Toast.makeText(this, "相机权限已给，回电脑再按一次手电筒", Toast.LENGTH_SHORT).show()
            finish()
            return
        }
        requestPermissions(arrayOf(Manifest.permission.CAMERA), PhoneControls.REQ_CAMERA)
    }

    override fun onRequestPermissionsResult(
        requestCode: Int,
        permissions: Array<out String>,
        grantResults: IntArray,
    ) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == PhoneControls.REQ_CAMERA) {
            val ok = grantResults.firstOrNull() == PackageManager.PERMISSION_GRANTED
            Toast.makeText(
                this,
                if (ok) "相机权限已给，回电脑再按一次手电筒" else "没给相机权限，手电筒用不了",
                Toast.LENGTH_SHORT
            ).show()
            finish()
        }
    }
}
