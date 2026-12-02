package com.meow.runtime.python;

import android.app.Activity;
import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import android.util.Log;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;

import com.chaquo.python.PyObject;
import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;

/**
 * Python 运行时模块的入口页：说明 + 卸载，同时保留启动探针。
 *
 * <p><b>原来只是个探针</b>（2026-12-02 改）：只打日志、不 setContentView，
 * 从桌面点图标是一片黑屏 —— 用户误把它当主应用装上后，看到黑屏更不知道
 * 这是什么、更不知道能不能卸。node 模块同款问题一并修了（NodeInfoActivity）。
 *
 * <p>现在：说明「这是插件不是主应用」+ 版本 + 「卸载此插件」按钮。
 * 与 node 模块保持同一形态，误装的人点进来就能自己处理掉。
 *
 * <p>探针保留在后台线程：Chaquopy 初始化要几秒，不能阻塞 UI；失败只写
 * logcat（不影响这个页面本身，用户仍能卸载）。
 *
 * <p>正式形态仍应是 Service（见 README 的遗留项）：Chaquopy 的 stdlib 在
 * 本 APK 的 assets 里，只有本进程的 AssetManager 读得到。这个 Activity
 * 只负责「让人看得懂、卸得掉」，与 Service 形态不冲突。
 */
public class ProbeActivity extends Activity {

    private static final String TAG = "MeowPy";

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);

        int pad = (int) (20 * getResources().getDisplayMetrics().density);
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setGravity(Gravity.CENTER_HORIZONTAL);
        root.setPadding(pad, pad, pad, pad);
        root.setBackgroundColor(0xFF101014);

        TextView title = new TextView(this);
        title.setText("猫窝 Python 运行时（插件）");
        title.setTextColor(0xFFEDEDF2);
        title.setTextSize(TypedValue.COMPLEX_UNIT_SP, 22);
        title.setGravity(Gravity.CENTER);
        root.addView(title, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT));

        TextView version = new TextView(this);
        version.setText("版本 " + versionName());
        version.setTextColor(0xFF9A9AA8);
        version.setTextSize(TypedValue.COMPLEX_UNIT_SP, 13);
        version.setGravity(Gravity.CENTER);
        LinearLayout.LayoutParams vp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        vp.topMargin = pad / 4;
        root.addView(version, vp);

        TextView desc = new TextView(this);
        desc.setText("这是猫窝播放器的运行时插件，不是主应用。\n"
                + "装错的话可以直接卸载；主应用需要 Python 时会在\n"
                + "「设置 → 运行时」里提示重新安装。");
        desc.setTextColor(0xFFB9B9C6);
        desc.setTextSize(TypedValue.COMPLEX_UNIT_SP, 14);
        desc.setGravity(Gravity.CENTER);
        desc.setLineSpacing(0f, 1.25f);
        LinearLayout.LayoutParams dp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        dp.topMargin = pad / 2;
        root.addView(desc, dp);

        Button uninstall = new Button(this);
        uninstall.setText("卸载此插件");
        uninstall.setAllCaps(false);
        uninstall.setOnClickListener(v -> {
            try {
                Intent i = new Intent(Intent.ACTION_DELETE,
                        Uri.parse("package:" + getPackageName()));
                startActivity(i);
            } catch (Throwable ignored) {
                // 系统没有卸载入口时保持在本页，用户仍可按返回离开
            }
        });
        LinearLayout.LayoutParams up = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        up.topMargin = pad;
        root.addView(uninstall, up);

        TextView hint = new TextView(this);
        hint.setText("如果系统确认框点不动：回到桌面/应用列表，选中「猫窝 Python 运行时」长按卸载。");
        hint.setTextColor(0xFF7E7E8C);
        hint.setTextSize(TypedValue.COMPLEX_UNIT_SP, 12);
        hint.setGravity(Gravity.CENTER);
        LinearLayout.LayoutParams hp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        hp.topMargin = pad / 2;
        root.addView(hint, hp);

        setContentView(root);
        /*
         * 遥控器设备上必须显式给按钮初始焦点：页面没有触摸，Activity 启动后
         * 焦点停在 DecorView，D-pad 不会自己走下来（MuMu 实测按 ↓/OK 无反应）。
         */
        uninstall.setFocusableInTouchMode(true);
        uninstall.requestFocus();

        // 探针：保留原来的链路自检（只写日志，不影响页面）
        new Thread(() -> {
            try {
                Log.i(TAG, "starting Chaquopy...");
                if (!Python.isStarted()) {
                    Python.start(new AndroidPlatform(getApplicationContext()));
                }
                Python py = Python.getInstance();
                PyObject sys = py.getModule("sys");
                Log.i(TAG, "python version = " + sys.get("version"));
                Log.i(TAG, "platform = " + sys.get("platform"));
                PyObject requests = py.getModule("requests");
                Log.i(TAG, "requests = " + requests.get("__version__"));
                PyObject urllib3 = py.getModule("urllib3");
                Log.i(TAG, "urllib3 = " + urllib3.get("__version__"));
                Log.i(TAG, "PROBE OK");
            } catch (Throwable t) {
                Log.e(TAG, "PROBE FAIL: " + t, t);
            }
        }, "py-probe").start();
    }

    private String versionName() {
        try {
            return getPackageManager().getPackageInfo(getPackageName(), 0).versionName;
        } catch (Throwable t) {
            return "?";
        }
    }
}
