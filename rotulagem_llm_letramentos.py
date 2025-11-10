import os
import time
import json
import pandas as pd
from tqdm import tqdm

import torch
from transformers import AutoTokenizer, AutoModelForCausalLM
from huggingface_hub import login

# =========================
# 1. CONFIGURAÇÃO INICIAL
# =========================

# Caminho do CSV de entrada
CSV_FILENAME = "planilha_final.csv"

# Caminho do CSV de saída
ARQUIVO_SAIDA = "planilha_rotulada.csv"

# Defina aqui o seu Token do Hugging Face
HF_TOKEN = os.environ.get("HF_TOKEN", None)

# Modelo local a ser usado
MODEL_ID = "meta-llama/Llama-3.2-3B-Instruct"


# =========================
# 2. TEMPLATE DO PROMPT
# =========================
prompt_template = """<|begin_of_text|><|start_header_id|>system<|end_header_id|>
Você é um pesquisador especialista em Educação, com foco em Letramentos. Sua função é analisar o texto a seguir e criar um rótulo temático.

Siga as regras de forma estrita. Sua resposta deve ser extremamente concisa.<|eot_id|><|start_header_id|>user<|end_header_id|>
REGRAS OBRIGATÓRIAS:
1. Sua resposta deve ser APENAS o rótulo, e nada mais. Não inclua introduções, prefixos, markdown, ou qualquer palavra extra.
2. O rótulo deve ser conciso (entre 2 a 4 palavras) e começar com "Letramento".
3. Se o tema principal do artigo não for um tipo de letramento ou for impossível de identificar com segurança, responda APENAS "Não Identificado".
4. Evite rótulos genéricos.
5. Use SOMENTE termos que apareçam no Título ou no Resumo; não invente termos ausentes no texto.
6. Se houver “letramento X” explícito no Título/Resumo, use exatamente essa forma (apenas ajuste capitalização).
7. Se não houver “letramento X” explícito, só forme o rótulo se houver UM domínio central claro e único; em caso de ambiguidade entre dois ou mais domínios, responda "Não Identificado".

ARTIGO PARA ANALISAR:
- Título: "{titulo}"
- Resumo: "{resumo}"<|eot_id|><|start_header_id|>assistant<|end_header_id|>
"""

print("✅ Template do prompt refinado pronto para uso.")


# =========================
# 3. FUNÇÃO DE LOGIN HF
# =========================

def huggingface_login():
    if HF_TOKEN:
        try:
            login(token=HF_TOKEN)
            print("✅ Login no Hugging Face realizado com sucesso!")
        except Exception as e:
            print(f"🚨 Erro ao fazer login no Hugging Face: {e}")
    else:
        print("ℹ️ HF_TOKEN não definido. Certifique-se de ter acesso local ao modelo ou configure o token se necessário.")


# =========================
# 4. CARREGAMENTO DO MODELO
# =========================

def carregar_modelo(model_id: str):
    print(f"Baixando e carregando o modelo '{model_id}'...")
    tokenizer = AutoTokenizer.from_pretrained(model_id)
    model = AutoModelForCausalLM.from_pretrained(
        model_id,
        torch_dtype=torch.bfloat16 if torch.cuda.is_available() else torch.float32,
        device_map="auto",
    )

    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token

    print("✅ Modelo carregado com sucesso!")
    return tokenizer, model


# =========================
# 5. FUNÇÃO DE ROTULAGEM
# =========================

def rotular_localmente(tokenizer, model, titulo: str, resumo: str) -> str:
    # Monta o prompt com os dados da linha
    prompt_final = prompt_template.format(titulo=titulo, resumo=resumo)

    # Tokenização com attention_mask
    inputs = tokenizer(
        prompt_final,
        return_tensors="pt",
        return_attention_mask=True
    ).to(model.device)

    # Geração determinística e curta
    outputs = model.generate(
        inputs["input_ids"],
        attention_mask=inputs["attention_mask"],
        max_new_tokens=15,
        eos_token_id=tokenizer.eos_token_id,
        pad_token_id=tokenizer.pad_token_id,
        do_sample=False,
    )

    # Recorta somente o que foi gerado após o prompt
    generated_tokens = outputs[0][inputs["input_ids"].shape[-1]:]
    rotulo = tokenizer.decode(generated_tokens, skip_special_tokens=True).strip()

    # Limpeza extra de tokens especiais, se escaparem
    rotulo = rotulo.replace("<|eot_id|>", "").strip()

    return rotulo or "Não Identificado"


# =========================
# 6. PIPELINE PRINCIPAL
# =========================

def main():
    # 6.1. Verifica CSV de entrada
    if not os.path.exists(CSV_FILENAME):
        print(f"🚨 ERRO: Arquivo '{CSV_FILENAME}' não encontrado no diretório atual.")
        return

    print(f"✅ Arquivo '{CSV_FILENAME}' encontrado. Carregando...")
    df_original = pd.read_csv(CSV_FILENAME)
    print("Amostra dos dados carregados:")
    print(df_original.head())

    # 6.2. Login no Hugging Face (se aplicável)
    huggingface_login()

    # 6.3. Carrega modelo e tokenizer
    tokenizer, model = carregar_modelo(MODEL_ID)

    # 6.4. Prepara saída
    colunas_finais = df_original.columns.tolist() + ["rotulo_gerado"]

    if os.path.exists(ARQUIVO_SAIDA):
        os.remove(ARQUIVO_SAIDA)
        print(f"ℹ️ Arquivo de saída existente '{ARQUIVO_SAIDA}' foi removido para reiniciar o processo.")

    with open(ARQUIVO_SAIDA, "w", newline="", encoding="utf-8") as f:
        df_header = pd.DataFrame(columns=colunas_finais)
        df_header.to_csv(f, index=False, header=True)

    # 6.5. Loop de rotulagem
    with open(ARQUIVO_SAIDA, "a", newline="", encoding="utf-8") as f:
        for index, row in tqdm(df_original.iterrows(), total=df_original.shape[0], desc="Rotulando Artigos"):
            titulo = row.get("title", "")
            resumo = str(row.get("abstract", ""))

            if pd.isna(titulo):
                titulo = ""
            if pd.isna(resumo):
                resumo = ""

            # Regra: se não há título e o resumo é muito curto, "Não Identificado"
            if not titulo and len(resumo.split()) < 10:
                resultado_texto = "Não Identificado"
            else:
                try:
                    resultado_texto = rotular_localmente(tokenizer, model, titulo, resumo)
                except Exception as e:
                    print(f"🚨 Erro durante a geração para a linha {index}: {e}")
                    resultado_texto = "ERRO_GERACAO_LOCAL"

            new_row_data = row.to_dict()
            new_row_data["rotulo_gerado"] = resultado_texto

            df_to_append = pd.DataFrame([new_row_data])
            df_to_append.to_csv(f, index=False, header=False)

    print(f"\n✅ Processamento concluído! Resultados salvos em '{ARQUIVO_SAIDA}'.")


if __name__ == "__main__":
    main()