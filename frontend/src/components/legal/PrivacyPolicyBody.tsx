import type { ReactNode } from "react";

/* 隐私政策正文（唯一真源）。
 *
 * 三处共用：独立页 /privacy、登录页的弹窗、设置页的弹窗。
 * 为什么必须是同一个组件：政策里的每个数字（保存期限、答复时限、备案号）
 * 都要能对得上；三份拷贝迟早会出现"设置页说 7 天、独立页说 15 天"，
 * 而这类不一致在监管眼里等于虚假告知。
 *
 * 内容纪律：
 *   - 只写代码里真实发生的事。写"可在设置中注销"而实际没有入口，就是虚假告知，
 *     比没有政策更糟；所以第 7 节如实写"邮件申请 + 人工处理"。
 *   - 出境的两项（浏览器厂商推送、联网检索）必须点出来，且标明地域。
 *   - 散文一律写成**物理上的一行**：JSX 会把换行折成一个空格，中英混排里
 *     那个空格会变成"内容 发出去"这种断口，肉眼看得很清楚。
 */

/* ---------------- 需要运营者确认的常量 ----------------
   OPERATOR 必须与 ICP 备案主体一致（个人备案写本人姓名，不要写成公司或团队名）。
   EMAIL 同时是注销申请的收件地址，改这里就三处同时生效。 */
export const PRIVACY = {
  operator: "冯靖豪",
  site: "知穗 Agent",
  domain: "myzhisui.cn",
  email: "3059591171@qq.com",
  icp: "皖ICP备2026021366号-2",
  icpHref: "https://beian.miit.gov.cn/",
  updated: "2026 年 11 月 30 日",
  effective: "2026 年 11 月 30 日",
  version: "v1.0",
  replyDays: "15 个工作日",
};

const { operator: OPERATOR, site: SITE, domain: DOMAIN, email: EMAIL, icp: ICP, replyDays: REPLY_DAYS } = PRIVACY;

/* 两张表的数据。写成数组而不是手写 <tr>：
   ① 手机上要变成"一条一卡"的堆叠布局，靠 td 的 data-label 生成小标题，
      手写 6+7 行、每行 3–4 个 data-label，改一处漏三处；
   ② 以后加一项只改一行数据。 */
const COLLECT_ROWS: [string, string, string][] = [
  ["账号信息", "登录名、密码（只保存不可逆散列，我们看不到明文）、邮箱（用于注册验证与找回密码）", "注册、绑定邮箱时"],
  ["第三方登录标识", "微信／支付宝返回的开放标识（openid）、昵称与头像", "你选择用微信或支付宝登录时"],
  ["你提交的内容", "对话文字与附件（图片、PDF、Word、文本）、资料库文件及其切分片段、语音输入（如使用）", "提问、上传、语音输入时"],
  ["学习与工具数据", "打卡、专注时长、课程表、提醒设置、四六级成绩（如查询）、反馈内容", "使用对应功能时"],
  ["设备与访问信息", "IP 地址、浏览器与系统标识、访问时间与路径", "访问本站时自动产生"],
  ["通知订阅信息", "浏览器推送端点与密钥", "仅在你主动开启提醒通知后"],
];

const THIRD_PARTY_ROWS: [string, string, string, string, boolean][] = [
  ["杭州深度求索（DeepSeek）", "生成回答、理解图片", "你的提问文字与所附图片/文档内容", "境内", false],
  ["阿里云百炼", "文本向量化（资料库检索）", "文档切分后的文本片段", "境内", false],
  ["腾讯云语音识别", "语音转文字", "你的录音", "境内", false],
  ["微信开放平台／支付宝开放平台", "第三方登录", "授权标识、昵称、头像", "境内", false],
  ["邮件服务商", "发送验证码与提醒邮件", "邮箱地址、邮件正文", "境内", false],
  ["浏览器推送通道（Chrome／Edge／Firefox／Safari）", "把提醒送到你的浏览器", "设备推送端点、通知标题与摘要", "境外", true],
  ["Serper（美国）", "联网检索公开网页", "检索关键词", "境外", true],
];

function Sec({ n, title, children }: { n: string; title: string; children: ReactNode }) {
  return (
    <section className="lg-sec">
      <h2 className="lg-h2">
        <span className="lg-num">{n}</span>
        {title}
      </h2>
      {children}
    </section>
  );
}

/**
 * 政策正文。
 * @param heading false 时省略页头（大标题与日期）—— 弹窗的头部已经写了这两样，
 *                正文里再来一遍就成了"标题套标题"。
 */
export default function PrivacyPolicyBody({ heading = true }: { heading?: boolean }) {
  return (
    <>
      {heading && (
        <>
          <p className="lg-kicker">隐私与安全</p>
          <h1 className="lg-h1">隐私政策</h1>
          <div className="lg-meta">
            <span>更新日期：{PRIVACY.updated}</span>
            <span>生效日期：{PRIVACY.effective}</span>
            <span>版本：{PRIVACY.version}</span>
          </div>
        </>
      )}

      <p className="lg-lead">这份政策说明 {SITE}（{DOMAIN}）会收集哪些信息、为什么收集、交给谁处理，以及你可以怎么把它们要回去或者删掉。我们尽量用能读懂的话写，不堆法条。</p>

      <Sec n="01" title="我们是谁">
        <p className="lg-p">本站由<strong>{OPERATOR}</strong>个人运营（非公司主体），网站备案号 <strong>{ICP}</strong>。在本政策中，「我们」指{OPERATOR}，「本站」指{SITE}（{DOMAIN}）。</p>
        <p className="lg-p">个人信息保护相关的问题、请求与投诉，都可以发到 <a className="lg-link" href={`mailto:${EMAIL}`}>{EMAIL}</a>，我们会在 {REPLY_DAYS}内答复。</p>
        <p className="lg-p">本政策只适用于本站。你从本站跳转到第三方网站（例如微信、支付宝的授权页）之后，那边如何收集信息由他们自己的政策约束。</p>
      </Sec>

      <Sec n="02" title="我们收集哪些信息">
        <p className="lg-p">我们不收集身份证号、通讯录、精确位置、相册等与功能无关的信息。下面是你实际会用到的每一类数据：</p>
        <div className="lg-scroll">
          <table className="lg-table lg-t3">
            <thead>
              <tr>
                <th>类别</th>
                <th>具体内容</th>
                <th>什么时候产生</th>
              </tr>
            </thead>
            <tbody>
              {COLLECT_ROWS.map(([kind, detail, when]) => (
                <tr key={kind}>
                  <td data-label="类别">{kind}</td>
                  <td data-label="具体内容">{detail}</td>
                  <td data-label="什么时候产生">{when}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="lg-p">主题、字号、侧栏状态这类偏好只存在你自己的浏览器里（localStorage），换设备或清缓存就没了，不会上传。</p>
      </Sec>

      <Sec n="03" title="我们为什么处理这些信息">
        <ul className="lg-list">
          <li><strong>提供你要求的功能</strong>：问答、资料库检索、学习工具、提醒。没有这些数据，功能本身无法运行。</li>
          <li><strong>账号与安全</strong>：登录、找回密码、防刷与防滥用、排查故障。</li>
          <li><strong>改进产品</strong>：我们只查看<strong>聚合后的</strong>使用统计（例如每天多少人提问），不针对个人做画像推送，也不把你的对话卖给任何人。</li>
          <li><strong>履行法定义务</strong>：按《网络安全法》等要求保存必要的访问日志。</li>
        </ul>
        <p className="lg-p">我们不会把你的个人信息用于广告投放，不会向任何第三方出售。</p>
      </Sec>

      <Sec n="04" title="我们会交给谁处理">
        <p className="lg-p">本站的回答由第三方大模型生成，资料库检索依赖向量化服务——这些环节必须把你的内容发出去才能算出结果。除此之外不共享给任何人。逐项列清楚：</p>
        <div className="lg-scroll">
          <table className="lg-table lg-t4">
            <thead>
              <tr>
                <th>服务方</th>
                <th>用途</th>
                <th>接收的信息</th>
                <th>地域</th>
              </tr>
            </thead>
            <tbody>
              {THIRD_PARTY_ROWS.map(([who, why, what, region, abroad]) => (
                <tr key={who}>
                  <td data-label="服务方">{who}</td>
                  <td data-label="用途">{why}</td>
                  <td data-label="接收的信息">{what}</td>
                  <td data-label="地域" className={abroad ? "lg-abroad" : undefined}>{region}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="lg-p">标记为<strong className="lg-abroad">境外</strong>的两项会把数据传输到中国大陆以外：浏览器推送由你所用浏览器的厂商通道送达；联网检索的关键词会发往境外的搜索服务。<strong>你可以不用它们</strong>——不开启提醒通知、不使用联网检索，就不会产生这两类传输。我们不会把账号身份（登录名、邮箱）随这两类请求发出。</p>
        <p className="lg-p">除上述情形，只有在以下情况才会对外提供：你明确同意；法律法规要求；司法机关或行政机关依法定程序调取；为保护你或他人的生命、财产安全所必需。</p>
      </Sec>

      <Sec n="05" title="存在哪里、保存多久">
        <p className="lg-p">数据存放在中国大陆境内的服务器（阿里云），不出售、不转移给无关第三方。</p>
        <ul className="lg-list">
          <li>账号与业务数据：账号存续期间保留；注销后按第 7 节删除。</li>
          <li>验证码：使用或过期后立即失效，不做长期留存。</li>
          <li>访问日志：依《网络安全法》要求保留不少于六个月。</li>
          <li>备份：定期轮换覆盖，随轮换周期自然清除。</li>
        </ul>
      </Sec>

      <Sec n="06" title="我们怎么保护它">
        <ul className="lg-list">
          <li>全站 HTTPS 传输；密码只存散列，任何人（包括我们）都无法还原明文。</li>
          <li>按账号隔离数据：你的会话、资料库、提醒只对你自己可见。</li>
          <li>后台接口逐个校验归属，越权访问一律按「不存在」处理。</li>
          <li>但请理解：<strong>没有任何系统能保证绝对安全</strong>。请不要在本站输入身份证号、银行卡号、密码等与学习无关的敏感信息。</li>
        </ul>
      </Sec>

      <Sec n="07" title="你的权利">
        <p className="lg-p">按《个人信息保护法》，你有权查阅、复制、更正、补充、删除自己的信息，也有权撤回同意、注销账号。</p>
        <ul className="lg-list">
          <li><strong>查阅与更正</strong>：登录后在「设置」里可以自行修改昵称、头像、密码与登录名。</li>
          <li><strong>删除单份资料</strong>：在资料库页面删除该库即可，索引与文件一并清除。</li>
          <li><strong>注销账号</strong>：目前<strong>没有自助注销入口</strong>，请用注册邮箱发信到 <a className="lg-link" href={`mailto:${EMAIL}?subject=注销申请`}>{EMAIL}</a>（标题写「注销申请」）。我们核对身份后会在 {REPLY_DAYS}内处理，删除账号、第三方绑定以及可追溯的业务数据。注销<strong>不可恢复</strong>。</li>
          <li><strong>撤回同意</strong>：关闭通知、清空资料库、停止使用并申请注销，都可以随时进行。</li>
          <li><strong>投诉</strong>：如果对我们的答复不满意，可以向属地网信、市场监管部门反映。</li>
        </ul>
        <p className="lg-p">出于安全与合规，注销后我们会保留一条不含登录名与邮箱的最小记录（仅内部编号），用于拒绝旧登录凭证的重放；这条记录不能用来识别你是谁。</p>
      </Sec>

      <Sec n="08" title="未成年人">
        <p className="lg-p">本站面向高校学生，不以不满 14 周岁的儿童为服务对象。如果你不满 14 周岁，请在监护人陪同下阅读本政策并取得其同意后再使用；若我们发现收集了不满 14 周岁儿童的信息，会尽快删除。</p>
      </Sec>

      <Sec n="09" title="关于 AI 生成的内容">
        <p className="lg-p">回答、解析与配图由大模型生成，<strong>可能不准确、不完整或已经过时</strong>。它不能替代老师、医生、律师等专业意见，请不要把生成内容直接当作考试答案、医疗建议或法律依据。涉及事实判断时，请以原始资料为准。</p>
        <p className="lg-p">你输入的内容会作为当次推理的上下文使用；我们不会用它训练自己的模型，但第三方模型服务方按其自身条款处理接口请求。</p>
      </Sec>

      <Sec n="10" title="Cookie 与本地存储">
        <p className="lg-p">本站不使用第三方广告 Cookie，也不做跨站追踪。我们只用必要的 Cookie 维持登录状态，用浏览器本地存储记住主题、字号、侧栏状态与最近使用记录。清除浏览器数据即可清掉这些本地内容（同时会退出登录）。</p>
      </Sec>

      <Sec n="11" title="政策的变更">
        <p className="lg-p">功能或处理方式发生变化时，我们会更新本页并修改顶部的更新日期；涉及你权利的重大变更，会在站内显著位置提示后再生效。继续使用即表示你接受更新后的政策，若不同意可以停止使用并申请注销。</p>
      </Sec>

      <Sec n="12" title="联系我们">
        <p className="lg-p">运营者：{OPERATOR}<br />邮箱：<a className="lg-link" href={`mailto:${EMAIL}`}>{EMAIL}</a><br />网站：{DOMAIN}<br />备案号：{ICP}</p>
      </Sec>
    </>
  );
}
