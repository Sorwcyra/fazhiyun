"""法智云 FZY-Law-7B 创空间应用：OpenAI 兼容接口 + 简易对话页面。

部署到 ModelScope 创空间后：
  - 页面地址：https://www.modelscope.cn/studios/<user>/fzy
  - OpenAI 兼容：https://<studio-domain>/v1/chat/completions  （base_url 填 .../v1）
"""
import os
import time
import uuid
import threading

import torch
import uvicorn
from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from pydantic import BaseModel
from transformers import AutoModelForCausalLM, AutoTokenizer

MODEL_ID = os.environ.get("MODEL_ID", "sorwcyra/fzy-law-7b")
MODEL_NAME = "fzy-law"

print(f"[boot] loading {MODEL_ID} ...", flush=True)
tok = AutoTokenizer.from_pretrained(MODEL_ID, trust_remote_code=True)
model = AutoModelForCausalLM.from_pretrained(
    MODEL_ID, torch_dtype=torch.bfloat16, device_map="auto", trust_remote_code=True
)
model.eval()
print(f"[boot] ready on {model.device}", flush=True)

LOCK = threading.Lock()
app = FastAPI(title="FZY-Law-7B")


class Msg(BaseModel):
    role: str
    content: str


class ChatReq(BaseModel):
    model: str = MODEL_NAME
    messages: list[Msg]
    max_tokens: int = 512
    temperature: float = 0.7
    top_p: float = 0.9


@app.get("/v1/models")
def list_models():
    return {"object": "list", "data": [{"id": MODEL_NAME, "object": "model", "owned_by": "sorwcyra"}]}


@app.post("/v1/chat/completions")
def chat(req: ChatReq):
    text = tok.apply_chat_template(
        [m.model_dump() for m in req.messages], tokenize=False, add_generation_prompt=True
    )
    ids = tok(text, return_tensors="pt").to(model.device)
    with LOCK, torch.no_grad():
        out = model.generate(
            **ids,
            max_new_tokens=min(req.max_tokens, 1024),
            do_sample=req.temperature > 0,
            temperature=max(req.temperature, 1e-5),
            top_p=req.top_p,
            repetition_penalty=1.05,
            pad_token_id=tok.eos_token_id,
        )
    ans = tok.decode(out[0][ids["input_ids"].shape[1]:], skip_special_tokens=True)
    n_in = int(ids["input_ids"].shape[1])
    n_out = int(out.shape[1]) - n_in
    return {
        "id": "chatcmpl-" + uuid.uuid4().hex[:12],
        "object": "chat.completion",
        "created": int(time.time()),
        "model": req.model,
        "choices": [{"index": 0, "message": {"role": "assistant", "content": ans}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": n_in, "completion_tokens": n_out, "total_tokens": n_in + n_out},
    }


PAGE = """<!doctype html>
<html lang="zh"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>法智云 · 法律微调模型</title>
<style>
*{box-sizing:border-box}body{margin:0;font:14px/1.7 -apple-system,"PingFang SC","Microsoft YaHei",sans-serif;
background:#f6f7f9;color:#1f2328}
.wrap{max-width:820px;margin:0 auto;padding:28px 16px 120px}
h1{font-size:20px;margin:0 0 4px}.sub{color:#6b7280;font-size:12.5px;margin-bottom:18px}
.msg{background:#fff;border:1px solid #e5e7eb;border-radius:10px;padding:12px 14px;margin:10px 0;white-space:pre-wrap}
.msg.u{background:#eef2ff;border-color:#c7d2fe}
.bar{position:fixed;left:0;right:0;bottom:0;background:#fff;border-top:1px solid #e5e7eb;padding:12px}
.bar .in{max-width:820px;margin:0 auto;display:flex;gap:8px}
textarea{flex:1;resize:none;height:52px;padding:10px;border:1px solid #d1d5db;border-radius:8px;font:inherit}
button{padding:0 18px;border:0;border-radius:8px;background:#4f46e5;color:#fff;font-weight:600;cursor:pointer}
button:disabled{opacity:.5}
.chip{display:inline-block;padding:2px 8px;margin:0 6px 6px 0;border:1px solid #d1d5db;border-radius:999px;
background:#fff;font-size:12px;cursor:pointer}
</style></head><body>
<div class="wrap">
<h1>法智云 · 法律微调模型</h1>
<div class="sub">Qwen2.5-7B-Instruct + LoRA 两阶段微调（DISC-Law-SFT）· 回答会标注《法律名称》第X条</div>
<div id="log"></div>
</div>
<div class="bar"><div class="in">
<textarea id="q" placeholder="输入法律问题，Enter 发送…"></textarea>
<button id="go">发送</button></div></div>
<script>
const log=document.getElementById('log'),q=document.getElementById('q'),go=document.getElementById('go');
const presets=['公司拖欠工资三个月怎么办？','借条和欠条有什么区别？','婚后父母出资买房离婚怎么分？'];
presets.forEach(t=>{const b=document.createElement('span');b.className='chip';b.textContent=t;
b.onclick=()=>{q.value=t;send();};log.appendChild(b);});
function add(cls,txt){const d=document.createElement('div');d.className='msg '+cls;d.textContent=txt;log.appendChild(d);
window.scrollTo(0,document.body.scrollHeight);return d;}
async function send(){
  const text=q.value.trim();if(!text)return;q.value='';
  add('u',text);const a=add('a','思考中…');go.disabled=true;
  try{
    const r=await fetch('/v1/chat/completions',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({model:'fzy-law',messages:[{role:'user',content:text}],max_tokens:512})});
    const j=await r.json();a.textContent=j.choices[0].message.content;
  }catch(e){a.textContent='请求失败：'+e;}
  go.disabled=false;
}
go.onclick=send;q.addEventListener('keydown',e=>{if(e.key==='Enter'&&!e.shiftKey){e.preventDefault();send();}});
</script></body></html>"""


@app.get("/", response_class=HTMLResponse)
def home():
    return PAGE


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "7860")))
