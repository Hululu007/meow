import SwiftUI

struct RootView: View {
    @ObservedObject var boot: Bootstrap

    /// TV 端开屏同款底色（brand_splash_bg #0B2220）：
    /// 品牌屏 → 网页首帧之间不留「白/黑一闪」。
    private let splashBG = Color(red: 0x0B / 255.0, green: 0x22 / 255.0, blue: 0x20 / 255.0)

    var body: some View {
        ZStack {
            splashBG.ignoresSafeArea()

            if let url = boot.webURL {
                /*
                 * 全屏铺满（和浏览器一样进刘海区），安全区交给页面自己算。
                 * 页面用 viewport-fit=cover + CSS env(safe-area-inset-*)
                 * 把顶栏/底栏推开（tokens.css 的 html[data-shell='ios'] 段）。
                 */
                WebView(url: url,
                        script: boot.bootScript,
                        onReady: { _ = Task { @MainActor in boot.webReady = true } },
                        onError: { message in _ = Task { @MainActor in
                            // 网页加载失败也算失败：开屏页留着并给出原因，可重试
                            boot.failText = message
                            boot.failed = true
                        } })
                    .ignoresSafeArea()
            }

            if !boot.webReady {
                /*
                 * 开屏页盖住整个启动过程（2026-11-24 用户要求）。
                 *
                 * 2026-12-08：从「深绿底 + 大图标」换成与网页品牌层同一张背景图
                 * + 白猫 + 应用名。之前图一（大图标）要一直停到 WebView 首帧，
                 * 和后面网页的品牌开屏不是同一张脸，用户会觉得"两个开屏"。
                 * 现在原生这层和网页层同图，过渡看不出切换。
                 * 只有**真的起不来**（缺 web 资源 / 静态服务失败 / 网页加载失败）
                 * 才显示一行原因 + 重试。
                 */
                ZStack {
                    Image("SplashBg")
                        .resizable()
                        .scaledToFill()
                        .ignoresSafeArea()

                    VStack(spacing: 16) {
                        SplashLogo()

                        Text("猫窝")
                            .font(.system(size: 30, weight: .bold))
                            .tracking(2)
                            .foregroundColor(.white)
                        Text("MEOW")
                            .font(.system(size: 12))
                            .tracking(6)
                            .foregroundColor(.white.opacity(0.62))

                        if boot.failed {
                            VStack(spacing: 12) {
                                Text(boot.failText)
                                    .font(.footnote)
                                    .foregroundColor(.white.opacity(0.72))
                                    .multilineTextAlignment(.center)
                                    .textSelection(.enabled)
                                    .padding(.horizontal, 28)
                                Button {
                                    boot.retry()
                                } label: {
                                    Text("重试")
                                        .font(.footnote.weight(.semibold))
                                        .padding(.horizontal, 22)
                                        .padding(.vertical, 9)
                                        .background(Color.white.opacity(0.12))
                                        .clipShape(Capsule())
                                        .foregroundColor(.white)
                                }
                            }
                            .padding(.top, 8)
                        }
                    }
                }
            }
        }
    }
}

/// 开屏图标：轻微呼吸（不改尺寸/位置，避免"跳一下"）。
private struct SplashLogo: View {
    @State private var pulse = false

    var body: some View {
        // 白猫透明图（与网页品牌层同一枚符号）；不再用带底的方形图标
        Image("SplashCat")
            .resizable()
            .interpolation(.high)
            .scaledToFit()
            .frame(width: 112)
            .scaleEffect(pulse ? 1.03 : 1.0)
            .animation(.easeInOut(duration: 1.1).repeatForever(autoreverses: true), value: pulse)
            .onAppear { pulse = true }
    }
}
