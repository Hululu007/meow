package com.meow.runtime.node;

import android.app.Activity;
import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;

/**
 * 运行时插件的「应用信息」页，同时充当桌面/应用列表里的入口。
 *
 * <p><b>为什么必须有这个 Activity</b>（2026-12-02 用户报障）：
 * node 模块原来声明里一个组件都没有 —— 装完后桌面、应用商店、应用列表
 * 都看不到它，只有系统设置里能翻到。用户误把它当主应用装上后，想卸载
 * 却"找不到这个应用"：主应用拉起的是系统卸载确认框，而 AOSP 的
 * UninstallerActivity 在无触摸设备上按钮拿不到 D-pad 焦点，遥控器怎么按
 * 都没反应，最后只能恢复出厂设置。
 *
 * <p>加 LAUNCHER 后：桌面/应用列表能选中它（可长按卸载），点进来还有
 * 一个明确的「卸载此插件」按钮 + 说明，误装的人能自己处理掉。
 *
 * <p>python 模块的 ProbeActivity 早就有 LAUNCHER，这里补齐成同一形态。
 *
 * <p><b>为什么用纯原生控件</b>：这个模块只有几 MB 的 .so，不引 AppCompat，
 * 用 android.app.Activity + LinearLayout 就够，别为一个说明页把包撑大。
 */
public class NodeInfoActivity extends Activity {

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
        title.setText("猫窝 Node 运行时（插件）");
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
                + "装错的话可以直接卸载，不影响主应用里的其它功能；\n"
                + "主应用需要 Node 时会在「设置 → 运行时」里提示重新安装。");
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
            /*
             * 卸载自己：ACTION_DELETE 会弹系统确认框。
             * 部分电视 ROM 的确认框按钮拿不到遥控器焦点 —— 所以这个页面
             * 同时提供「返回桌面长按图标卸载」的说明（见下方 hint），
             * 两条路都走不通才需要系统设置。
             */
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
        hint.setText("如果系统确认框点不动：回到桌面/应用列表，选中「猫窝 Node 运行时」长按卸载。");
        hint.setTextColor(0xFF7E7E8C);
        hint.setTextSize(TypedValue.COMPLEX_UNIT_SP, 12);
        hint.setGravity(Gravity.CENTER);
        LinearLayout.LayoutParams hp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        hp.topMargin = pad / 2;
        root.addView(hint, hp);

        setContentView(root);
        /*
         * 遥控器设备上必须显式给按钮初始焦点：这个页面没有触摸，
         * Activity 启动后焦点停在 DecorView，D-pad 不会自己走下来
         * （实测 MuMu：按 ↓/OK 毫无反应，看着像按钮坏了）。
         */
        uninstall.setFocusableInTouchMode(true);
        uninstall.requestFocus();
    }

    private String versionName() {
        try {
            return getPackageManager().getPackageInfo(getPackageName(), 0).versionName;
        } catch (Throwable t) {
            return "?";
        }
    }
}
