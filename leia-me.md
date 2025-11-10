# Scripts do Estudo de Letramentos com LLMs

Este repositório reúne os scripts utilizados para compor a metodologia do artigo:

**“Tipos de Letramento na Produção Científica Brasileira: Mapeamento e Tendências Analisados por Modelos de Linguagem (LLMs)”**

O pipeline é organizado em duas fases complementares:

1. Coleta e pré-processamento automatizado dos registros na OpenAlex.  
2. Classificação automática dos tipos de letramento com um modelo de linguagem (LLM).

Os dois arquivos abaixo correspondem diretamente ao fluxo metodológico descrito no artigo.

---

## 1. `openalex_coleta_limpeza.py`

Implementa a **Fase 1 – Coleta e Limpeza dos Dados**.

**O que faz**

- Consulta a API da OpenAlex usando:
  - termo `letramento` em título ou resumo;
  - idioma `pt`.
- Percorre todos os resultados com paginação por `cursor`.
- Para cada registro:
  - Reconstrói o resumo a partir de diferentes campos (`abstract`, `abstract_inverted_index`, `abstracts`).
  - Limpa o texto (quebras de linha, hifenização, espaços) e registra se houve truncamento.
  - Resolve o ano de publicação a partir de múltiplas fontes e marca casos suspeitos.
  - Remove:
    - registros duplicados por `id`;
    - registros sem título **e** sem resumo.
- Gera:
  - `planilha_final.csv` (corpus final limpo, usado na fase seguinte);
  - `openalex_letramento_pt_removed.csv` (registros descartados + motivo).

**Como executar**

```bash
pip install -r requirements.txt
python openalex_coleta_limpeza.py
```

## 2. `rotulagem_llm_letramentos.py`

Implementa a **Fase 2 – Identificação dos Tipos de Letramento com LLM**.

**O que faz**

- Lê o arquivo de entrada `planilha_final.csv` (gerado pela Fase 1).
- Usa um prompt estruturado para que o modelo de linguagem:
  - retorne **apenas** um rótulo entre 2 e 4 palavras;
  - inicie sempre com `Letramento`;
  - utilize apenas termos presentes no título e/ou resumo;
  - responda `Não Identificado` em casos ambíguos ou sem tipo claro.
- Carrega o modelo `meta-llama/Llama-3.2-3B-Instruct` via `transformers`.
- Processa cada artigo e gera:
  - `planilha_rotulada_local.csv` contendo todas as colunas originais + a coluna `rotulo_gerado`.

**Requisitos importantes**

- É necessário um token válido do Hugging Face para acesso ao modelo:
  ```bash
  export HF_TOKEN="seu_token_aqui"
  ```
- Esta etapa é computacionalmente custosa, especialmente em grandes volumes de artigos. 
  - recomenda-se uso de GPU com memória adequada.
