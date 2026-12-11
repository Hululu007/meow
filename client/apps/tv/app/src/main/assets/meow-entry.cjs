// TV node 入口（wrapper）
//
// nodejs-mobile 一进程只能 node_start 一次（iOS NodeBridge 同款限制），
// 所以弹幕与 Park 服务必须在同一个 node 进程里串起来 —— 与 iOS 的
// meow-entry.cjs 同一形态。失败各自只记日志：弹幕挂了不影响 park，
// park 挂了不影响弹幕，更不带走 App。
//
// 目录约定（NodeService 解压后）：
//   <payload>/launch.js           弹幕启动器（copyLauncher 从 assets 拷）
//   <payload>/node-park/          park 载荷（node-payload-park.zip 解压）
//     ├── park-server.js          HTTP 服务（监听 19332）
//     ├── park-engine.js          引擎
//     ├── park-host.js            Park 契约宿主
//     └── node_modules/linkedom
const path = require('path')
const fs = require('fs')
const { pathToFileURL } = require('url')

/*
 * launch.js 是 ESM（import 语法），CJS 里 require 会抛 ERR_REQUIRE_ESM ——
 * 必须用动态 import()。import() 返回 Promise，await 后 event loop 继续，
 * 服务（HTTP 监听）挂住进程。
 */
;(async () => {
  // 1) 弹幕服务
  try {
    await import(pathToFileURL(path.join(__dirname, 'launch.js')).href)
    console.log('[entry] danmu started')
  } catch (e) {
    console.log('[entry] danmu failed: ' + (e && e.message))
  }

  // 2) Park 服务（源脚本从 {dataDir}/park-sources 读，导入源包时由 Java 下载）
  //    wrapper 在 files/node-danmu/，dataDir = files/gateway → 相对 ../gateway/park-sources
  try {
    if (!process.env.PARKRT_SOURCES) {
      process.env.PARKRT_SOURCES = path.join(__dirname, '..', 'gateway', 'park-sources')
    }
    // HGhubX 包与状态：包由 Java 的 syncHgxSources 落盘，storage 落在 gateway/hgx-state
    // （持久、和配置同目录，清数据/备份都跟 config 走）。
    if (!process.env.HGXRT_SOURCES) {
      process.env.HGXRT_SOURCES = path.join(__dirname, '..', 'gateway', 'hgx-sources')
    }
    if (!process.env.HGXRT_STATE) {
      process.env.HGXRT_STATE = path.join(__dirname, '..', 'gateway', 'hgx-state')
    }
    console.log('[entry] park sources -> ' + process.env.PARKRT_SOURCES)
    console.log('[entry] hgx sources -> ' + process.env.HGXRT_SOURCES)
    const park = path.join(__dirname, 'node-park', 'park-server.js')
    if (fs.existsSync(park)) {
      await import(pathToFileURL(park).href)
      console.log('[entry] park started')
    } else {
      console.log('[entry] park payload missing: ' + park)
    }
  } catch (e) {
    console.log('[entry] park failed: ' + (e && e.message))
  }
})()
