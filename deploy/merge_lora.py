"""合并 LoRA adapter 到基座，产出独立模型（不依赖 LLaMA-Factory）。

用法：
  python merge_lora.py                       # 用 final-adapter
  ADAPTER=/mnt/workspace/saves/disc-lora/checkpoint-3000 python merge_lora.py

产出：/mnt/workspace/fzy-law-7b（约 15GB，可直接 vllm serve 或上传魔搭）
"""
import os, torch
from transformers import AutoModelForCausalLM, AutoTokenizer
from peft import PeftModel

BASE    = '/mnt/workspace/base_model'
ADAPTER = os.environ.get('ADAPTER', '/mnt/workspace/saves/disc-lora/final-adapter')
OUT     = os.environ.get('OUT', '/mnt/workspace/fzy-law-7b')

print('base   :', BASE)
print('adapter:', ADAPTER)
print('output :', OUT)

tok = AutoTokenizer.from_pretrained(BASE)
model = AutoModelForCausalLM.from_pretrained(BASE, dtype=torch.bfloat16, device_map='cuda')
model = PeftModel.from_pretrained(model, ADAPTER)
model = model.merge_and_unload()
model.save_pretrained(OUT, max_shard_size='4GB')
tok.save_pretrained(OUT)
print('DONE ->', OUT)
