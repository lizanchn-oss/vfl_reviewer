// Optional maintainer step after editing distribution markdown. No runtime dependency.
const {readFileSync,writeFileSync}=require('node:fs');
const {join}=require('node:path');
const {marked}=require('marked');
const base=join(__dirname,'distribution');
const style=`
:root{font:16px/1.78 system-ui,"Microsoft YaHei","PingFang SC",sans-serif;color:#172332;background:#fff}
*{box-sizing:border-box}body{max-width:1040px;margin:auto;padding:38px 40px 68px;overflow-wrap:anywhere}
header{display:flex;justify-content:space-between;gap:16px;border-bottom:1px solid #d7dfe6;padding-bottom:12px;font-size:14px;color:#536271}
h1,h2,h3{font-weight:650;line-height:1.38;letter-spacing:-.015em}h1{font-size:30px;margin:24px 0 14px}
h2{font-size:22px;margin:36px 0 12px}h3{font-size:18px;margin:28px 0 12px}
a{color:#075dc6;text-decoration-thickness:1px;text-underline-offset:3px}a:hover{color:#123968}
p,ol,ul{margin:10px 0}ol,ul{padding-left:1.55em}li+li{margin-top:4px}
blockquote{margin:14px 0;padding:1px 18px;border-left:3px solid #075dc6;background:#f1f6fc}
code,pre{font: .94em/1.65 Consolas,"SFMono-Regular",monospace;background:#f1f4f7}code{padding:2px 4px}pre{padding:12px;overflow:auto}pre code{padding:0}
img{display:block;width:100%;height:auto;margin:18px 0}img[src$="report-preview.png"]{border:1px solid #d7dfe6}
.table{overflow-x:auto;margin:14px 0}table{width:100%;border-collapse:collapse;font-size:15px;min-width:600px}
td,th{text-align:left;padding:8px 12px;border-bottom:1px solid #d7dfe6}th{background:#f1f4f7}th,td:first-child{white-space:nowrap}
hr{border:0;border-top:1px solid #d7dfe6;margin:30px 0 16px}
@media(max-width:650px){body{padding:16px;font-size:15px}h1{font-size:25px}h2{font-size:20px}header{font-size:13px}}
@media print{header{display:none}body{padding:0}h2,h3{break-after:avoid}img,table{break-inside:avoid}}`;
for(const filename of ['README.md','docs/guide.md','docs/excel.md','docs/OpenCode-ACP.md']){
    const md=readFileSync(join(base,filename),'utf8');
    const home=filename==='README.md';
    const heading=md.split('\n')[0].replace(/^# /,'');
    const body=marked.parse(md)
      .replaceAll('<table>','<div class="table"><table>').replaceAll('</table>','</table></div>')
      .replace(/href="((?:\.\.\/README|docs\/(?:guide|excel|OpenCode-ACP)|guide))\.md"/g,'href="$1.html"')
      .replace(/<img src="([^"]+)"[^>]*>/g,'<a href="$1">$&</a>');
    const nav=home?'<span>CodeAgent / OpenCode</span><a href="demo/review.html">查看示例报告 ↗</a>':'<a href="../README.html">← 快速上手</a><span>VFL Review 0.8.4</span>';
    writeFileSync(join(base,filename.replace(/md$/,'html')), `<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>${heading}</title><style>${style}</style></head><body><header>${nav}</header><main>${body}</main></body></html>\n`);
}
