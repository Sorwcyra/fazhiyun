"""法智云法律模型 SFT 训练脚本（AMD MI300X / ROCm，绕开 LLaMA-Factory 静默 exit(0) 问题）。

用法（魔搭 DSW，/mnt/workspace 为持久化云盘）：
  SMOKE=1 python train_sft.py    # 500 条冒烟
  python train_sft.py            # 全量 166,758 条，batch 16，断点自动可续
  RESUME=1 python train_sft.py   # 从最新 checkpoint 续训（新实例/续时长用）

2026-10-20 验证：冒烟 loss 1.16→0.39 EXIT=0；全量 batch16 无梯度检查点（192G 显存充裕）。
"""
import os, json, torch
from torch.utils.data import Dataset
from transformers import AutoModelForCausalLM, AutoTokenizer, Trainer, TrainingArguments
from peft import LoraConfig, get_peft_model

BASE  = '/mnt/workspace/base_model'
DATA  = '/mnt/workspace/LLaMA-Factory/data/disc_pair.json'
OUT   = '/mnt/workspace/saves/disc-lora'
MAXN  = 2048
SMOKE = os.environ.get('SMOKE') == '1'

tok = AutoTokenizer.from_pretrained(BASE)
IMEND = tok.convert_tokens_to_ids('<|im_end|>')
rows = json.load(open(DATA))
if SMOKE:
    rows = rows[:500]
print('样本数:', len(rows))


class SFTData(Dataset):
    def __init__(self, rows):
        self.rows = rows

    def __len__(self):
        return len(self.rows)

    def __getitem__(self, i):
        r = self.rows[i]
        prompt_text = tok.apply_chat_template(
            [{'role': 'user', 'content': r['instruction']}],
            tokenize=False, add_generation_prompt=True)
        prompt_ids = tok(prompt_text, add_special_tokens=False)['input_ids']
        resp_ids = tok(r['output'], add_special_tokens=False)['input_ids'] + [IMEND]
        full_ids = (prompt_ids + resp_ids)[:MAXN]
        n_prompt = min(len(prompt_ids), len(full_ids))
        labels = [-100] * n_prompt + list(full_ids[n_prompt:])
        if all(v == -100 for v in labels):
            labels[-32:] = full_ids[-32:]
        return {'input_ids': full_ids, 'labels': labels}


def collate(batch):
    maxlen = max(len(b['input_ids']) for b in batch)
    pad = tok.pad_token_id or tok.eos_token_id
    ii, ll, aa = [], [], []
    for b in batch:
        n = maxlen - len(b['input_ids'])
        ii.append(b['input_ids'] + [pad] * n)
        ll.append(b['labels'] + [-100] * n)
        aa.append([1] * len(b['input_ids']) + [0] * n)
    return {'input_ids': torch.tensor(ii),
            'labels': torch.tensor(ll),
            'attention_mask': torch.tensor(aa)}


model = AutoModelForCausalLM.from_pretrained(BASE, dtype=torch.bfloat16, device_map='cuda')
model = get_peft_model(model, LoraConfig(
    r=16, lora_alpha=32, lora_dropout=0.05,
    target_modules='all-linear', task_type='CAUSAL_LM'))
model.print_trainable_parameters()
model.gradient_checkpointing_disable()

args = TrainingArguments(
    output_dir=OUT,
    per_device_train_batch_size=2 if SMOKE else 16,
    gradient_accumulation_steps=1,
    learning_rate=5e-5, num_train_epochs=1.0,
    lr_scheduler_type='cosine', warmup_ratio=0.03,
    logging_steps=5 if SMOKE else 20, save_steps=500 if SMOKE else 1000,
    save_total_limit=3, bf16=True, report_to=[],
    dataloader_num_workers=8, seed=42,
)
trainer = Trainer(model=model, args=args, train_dataset=SFTData(rows), data_collator=collate)
resume = True if os.environ.get('RESUME') == '1' else None
trainer.train(resume_from_checkpoint=resume)
if not SMOKE:
    trainer.save_model(OUT + '/final-adapter')
    tok.save_pretrained(OUT + '/final-adapter')
print('DONE')
