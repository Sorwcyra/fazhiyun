"""训后验证：加载基座 + LoRA adapter，问两个法律问题看输出质量（不依赖 LLaMA-Factory）。

用法：
  python verify_chat.py                        # 用 final-adapter
  ADAPTER=/mnt/workspace/saves/disc-lora/checkpoint-3000 python verify_chat.py

验收标准：回答带「第X条」条号、语气专业、不胡编乱造。
"""
import os, torch
from transformers import AutoModelForCausalLM, AutoTokenizer
from peft import PeftModel

BASE    = '/mnt/workspace/base_model'
ADAPTER = os.environ.get('ADAPTER', '/mnt/workspace/saves/disc-lora/final-adapter')

QUESTIONS = [
    '婚后父母出资买房，离婚时房子怎么分？',
    '借条和欠条有什么区别？',
    '公司拖欠工资三个月，员工可以怎么办？',
]

tok = AutoTokenizer.from_pretrained(BASE)
model = AutoModelForCausalLM.from_pretrained(BASE, dtype=torch.bfloat16, device_map='cuda')
model = PeftModel.from_pretrained(model, ADAPTER)
model.eval()

for q in QUESTIONS:
    text = tok.apply_chat_template(
        [{'role': 'user', 'content': q}], tokenize=False, add_generation_prompt=True)
    ids = tok(text, return_tensors='pt').to('cuda')
    with torch.no_grad():
        out = model.generate(**ids, max_new_tokens=512, do_sample=True,
                             temperature=0.7, top_p=0.9, repetition_penalty=1.05)
    ans = tok.decode(out[0][ids['input_ids'].shape[1]:], skip_special_tokens=True)
    print('问：', q)
    print('答：', ans.strip())
    print('-' * 60)
