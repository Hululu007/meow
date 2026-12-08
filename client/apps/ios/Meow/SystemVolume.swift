import MediaPlayer
import UIKit

/// 系统媒体音量（iOS）。
///
/// <p>WKWebView 里 `video.volume = x` 是**静默无效**的（iOS 不允许网页控制音量），
/// 所以播放页的右侧竖滑与底栏音量条此前都只能改一个假的元素音量：
/// 用户看到滑条动了，声音不变，还会留下一个「请用手机侧键」的浮层。
///
/// <p>这里借 `MPVolumeView` 的 slider 写系统音量。这是 iOS 上唯一不需要私有
/// 框架的做法（MPVolumeView 是公开 API；直接 setValue 依赖其内部 slider）。
/// App 只侧载、不上架，风险可控。
///
/// <p>`MPVolumeView` 必须先挂进窗口，subviews 里才会出现 `UISlider`，所以
/// `attach()` 放在启动时调一次，控件本身挪到屏幕外、透明度降到几乎不可见。
///
/// <p>★ 2026-11-25 真机：启动时窗口还没建好，attach 拿不到 window，slider 永远
/// 为空、音量怎么滑都不变（且没有任何报错）。现在失败会延时重试并写日志。
///
/// <p>系统音量 HUD 不会出现：iOS 13+ 程序化改音量本来就不弹 HUD（只有侧键弹）。
/// 播放页自己的百分比浮层就是反馈，不伪造系统 HUD。
enum SystemVolume {
    /*
     * ★ 1×1 放在窗口内（不是 -2000 屏外）：slider 只有真正在窗口可见范围内
     *   才会跟随系统音量更新（屏外时侧键改了它也不动，2026-12-08 真机实报
     *   "侧键按了底栏不变"）。alpha 0.01 + 关闭交互，肉眼不可见、不吃触摸。
     */
    private static let volumeView = MPVolumeView(
        frame: CGRect(x: 0, y: 0, width: 1, height: 1)
    )
    private static var retryCount = 0
    /// 最近一次"我们自己写 slider"的时间：用来过滤自己写入产生的 KVO 回声
    private static var lastWriteAt: CFTimeInterval = 0
    static func attach() {
        guard volumeView.superview == nil else { return }
        volumeView.alpha = 0.01
        volumeView.isUserInteractionEnabled = false
        volumeView.clipsToBounds = true
        let scenes = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }
        let window = scenes.flatMap { $0.windows }.first(where: { $0.isKeyWindow })
            ?? scenes.first?.windows.first
        guard let window else {
            // 启动早期窗口还没出来：延时重试（覆盖冷启动），失败次数有上限
            if retryCount < 8 {
                retryCount += 1
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { attach() }
            }
            return
        }
        window.addSubview(volumeView)
        // 让 MPVolumeView 立刻建出内部 slider（不等下一帧，启动时就要能读音量）
        volumeView.layoutIfNeeded()
        LaunchLog.write(
            "system volume attached (slider=\(slider == nil ? "no" : "yes"), "
            + "value=\(sliderPct.map(String.init) ?? "-"))")
    }

    /// 刚写过 slider（500ms 内）：KVO 回声/轮询都要让路，别把中间值当成侧键。
    static var recentlyWrote: Bool { CACurrentMediaTime() - lastWriteAt < 0.5 }

    private static var slider: UISlider? {
        attach()
        volumeView.layoutIfNeeded()
        return volumeView.subviews.compactMap { $0 as? UISlider }.first
    }

    /// 当前系统媒体音量 0–100；读不到返回 -1。
    ///
    /// <p>★ 读音量**不能**走 slider getter：那个会触发 attach，把 MPVolumeView
    /// 挂进窗口（启动时读一次快照就全局抑制系统音量 HUD，2026-11-26 用户报
    /// 「任意页面按音量键都没有系统音量条」）。会话的 outputVolume 不依赖视图。
    static func current() -> Int {
        let v = AVAudioSession.sharedInstance().outputVolume
        if v > 0 { return Int((v * 100).rounded()) }
        // 会话未激活时读数是 0：只有已经挂载才读 slider（绝不在这里 attach）
        if let s = sliderPct { return s }
        return 0
    }

    /// MPVolumeView 的 slider 读数（0–100）；未挂载/拿不到返回 nil。
    ///
    /// <p>挂载期间 slider 跟随系统音量（硬件键也会更新），可用来交叉验证
    /// `outputVolume`：会话被系统/VLC 解激活时 outputVolume 恒 0，但 slider
    /// 仍是真实音量（2026-12-08 真机实报"侧键能听到声音、底栏不动"）。
    /// 只读已挂载的视图，**不**在这里 attach。
    static var sliderPct: Int? {
        guard volumeView.superview != nil else { return nil }
        volumeView.layoutIfNeeded()
        guard let s = volumeView.subviews.compactMap({ $0 as? UISlider }).first else {
            return nil
        }
        return Int((s.value * 100).rounded())
    }

    /// 观察 slider 的音量变化（侧键也会驱动它，比 outputVolume KVO 可靠）。
    ///
    /// <p>必须已经挂载（`attach()` 成功）才能拿到内部 slider；拿不到返回 nil，
    /// 调用方应稍后重试。回调在 slider 所在线程，调用方自己切主线程。
    static func observeSlider(_ handler: @escaping (Int) -> Void) -> NSKeyValueObservation? {
        guard let s = slider else { return nil }
        return s.observe(\.value, options: [.new]) { _, change in
            guard let v = change.newValue else { return }
            // 自己写 slider 引起的回声不推：拖动时中间值晚到会把底栏拽回去
            guard !recentlyWrote else { return }
            handler(Int((v * 100).rounded()))
        }
    }

    /// 离开播放页：把 MPVolumeView 摘掉，恢复系统音量 HUD 与系统悬浮层。
    ///
    /// <p>MPVolumeView 只要在窗口层级里，iOS 就会把系统音量 HUD 全局压掉
    /// （业界已知行为）。播放页自己的百分比浮层够用；其它页面应该让系统接管。
    static func detach() {
        guard volumeView.superview != nil else { return }
        volumeView.removeFromSuperview()
        LaunchLog.write("system volume detached (hud restored)")
    }

    /// 设系统媒体音量 0–100。slider 不存在（极少见）时静默失败。
    static func set(_ pct: Int) {
        guard let s = slider else {
            LaunchLog.write("system volume: slider missing (write \(pct))")
            return
        }
        lastWriteAt = CACurrentMediaTime()
        s.value = Float(max(0, min(100, pct))) / 100
        // 两个事件都发：不同 iOS 版本上 MPVolumeView 只认其中一个
        s.sendActions(for: .valueChanged)
        s.sendActions(for: .touchUpInside)
    }
}
