# 🌦️ Pipeline Tempo: Modern Embedded Data Stack Pipeline

[![Python](https://shields.io)](https://python.org)
[![Docker](https://shields.io)](https://docker.com)
[![DuckDB](https://shields.io)](https://duckdb.org)
[![Linux](https://shields.io)](https://dietpi.com)

Um pipeline de dados analítico ponta a ponta (ELT) projetado sob a filosofia de **Embedded Data Stack** para coletar, tratar e armazenar dados de previsão do tempo semanais de uma localidade geográfica específica. 

O projeto foi intencionalmente arquitetado para rodar de forma ultra-eficiente em um ambiente de hardware severamente limitado (**Raspberry Pi 3B com 1GB de RAM**), integrando tolerância a falhas físicas através de um arranjo de discos em **RAID 1**.

---

## 🏗️ Arquitetura de Dados & Componentes

Em vez de adotar pilhas tradicionais e pesadas de Big Data (como Apache Airflow, PostgreSQL e Spark), este projeto implementa soluções de alto desempenho com consumo de memória próximo a zero em modo ocioso:

```text
  [ BrasilAPI ]
        │  (Requisição Semanal via API do CPTEC/INPE)
        ▼
┌────────────────────────────────────────────────────────┐
│  DOCKER CONTAINER (Python 3.11 Slim)                   │
│  ┌──────────────────────────────────────────────────┐  │
│  │ Extração (Requests) -> Staging (RAM)             │  │
│  │ Transformação & Idempotência (Upsert)            │  │
│  └──────────────────────────────────────────────────┘  │
└───────────────────────┬────────────────────────────────┘
                        │
                        ▼ (Persistência Direta)
┌────────────────────────────────────────────────────────┐
│  ARMAZENAMENTO EM STORAGE EXTERNO (RAID 1)             │
│  ├── 💾 clima_data_warehouse.db (DuckDB / Analytics)  │
│  └── 📁 camada_raw/historico_*.parquet (Cold Storage)  │
└────────────────────────────────────────────────────────┘
```

1. **Camada de Ingestão & Execução (Docker + Python):** Container isolado baseado em `python:3.11-slim` garantindo o uso de pacotes *Wheels* pré-compilados para arquitetura ARM64, poupando 100% do uso de CPU no build.
2. **Camada de Orquestração (Cron Trigger):** Em vez de ferramentas de agendamento que consomem RAM continuamente, o pipeline é disparado nativamente pelo **Cron do Linux** todo domingo à meia-noite. O container sobe, processa os dados em menos de 5 segundos e se auto-destrói (`--rm`), devolvendo os recursos ao sistema.
3. **Data Warehouse Analítico (DuckDB):** Banco de dados OLAP baseado em arquivo. Entrega performance vetorial para consultas de Data Science sem a necessidade de manter um servidor de banco tradicional ativo 24/7.
4. **Armazenamento Frio (Parquet):** O pipeline gera snapshots compactados em formato colunar Parquet, garantindo portabilidade, compressão de disco e facilidade de integração com ferramentas de nuvem (como AWS S3 ou Google Cloud Storage).

---

## 🛠️ Modelagem do Data Warehouse (Camada Medalhão)

O pipeline gerencia o ciclo de vida do dado dividindo-o logicamente em tabelas dentro do DuckDB:

*   **Camada Bronze (Staging):** Tabela temporária em memória RAM (`staging_clima_semanal`) que recebe o payload bruto decodificado da API.
*   **Camada Silver (Fato Final):** Tabela persistida no RAID 1 (`fato_previsao_clima`). Aplica o conceito de **Idempotência (Upsert)**: antes de inserir o novo lote semanal, o script remove registros antigos que possuam sobreposição de datas de previsão, eliminando dados duplicados.

---

## 🚀 Como Executar o Projeto

### 1. Pré-requisitos
* Docker instalado no sistema.
* Variáveis de ambiente configuradas em um arquivo `.env`.

### 2. Estrutura de Pastas no Servidor
Garanta que a pasta do projeto esteja estruturada no seu storage conforme o padrão abaixo:
```text
data_pipeline/
├── dw/
│   └── camada_raw/
├── prod.env
└── script/
    ├── Dockerfile
    └── main.py
```

### 3. Configurar Variáveis de Ambiente (`prod.env`)
Crie o arquivo `prod.env` passando as coordenadas (Latitude e Longitude) da cidade que deseja monitorar:
```ini
PIPELINE_ENV=PROD
DW_PATH=/app/dw/clima_data_warehouse.db
PARQUET_DIR=/app/dw/camada_raw
LOCAL_LATITUDE=-23.5489
LOCAL_LONGITUDE=-46.6388
```

### 4. Compilar o Container
Entre na pasta `script/` e execute o build desativando o BuildKit para compatibilidade com motores Docker minimalistas de placas embarcadas:
```bash
DOCKER_BUILDKIT=0 sudo docker build -t pipeline-clima .
```

### 5. Execução Manual (Teste)
Para rodar e testar a consistência do pipeline imediatamente, execute a partir da raiz do projeto:
```bash
sudo docker run --rm --env-file prod.env -v $(pwd)/dw:/app/dw pipeline-clima
```

### 6. Automação Semanal (Production Trigger)
Para automatizar o pipeline, adicione a instrução abaixo ao `crontab -e` do seu servidor Linux. Ela programará a execução para **todo domingo às 00:00**, salvando um histórico de logs para auditoria:
```text
0 0 * * 0 docker run --rm --env-file /caminho/do/seu/storage/prod.env -v /caminho/do/seu/storage/dw:/app/dw pipeline-clima >> /caminho/do/seu/storage/pipeline_clima.log 2>&1
```

---

## 📊 Estrutura do Dado Armazenado (Schema)

A tabela final `fato_previsao_clima` no DuckDB possui a seguinte estrutura analítica:


| Campo | Tipo | Descrição |
| :--- | :--- | :--- |
| `cidade` | VARCHAR | Nome do município retornado pela BrasilAPI |
| `estado` | VARCHAR | Sigla da Unidade Federativa (UF) |
| `data_previsao` | DATE | Data exata da meteorologia prevista (AAAA-MM-DD) |
| `condicao` | VARCHAR | Sigla meteorológica oficial do CPTEC |
| `condicao_desc` | VARCHAR | Descrição amigável por extenso (Ex: Parcialmente Nublado) |
| `temp_min` | INT | Temperatura mínima prevista em °C |
| `temp_max` | INT | Temperatura máxima prevista em °C |
| `indice_uv` | INT | Índice máximo de radiação ultravioleta estimado |
| `coletado_em` | VARCHAR | Timestamp da execução do pipeline (Data de ingestão) |

---

## 🧠 Aprendizados e Decisões de Engenharia

*   **Evitando o Out-Of-Memory (OOM):** A substituição do Alpine Linux pelo Debian Slim reduziu o consumo de memória RAM durante o build de **~600MB para menos de 40MB**, pois eliminou a necessidade de compilar o motor C++ do DuckDB nativamente, utilizando binários pré-compilados (`.whl`).
*   **Idempotência:** A inclusão da query de `DELETE` condicional baseada na Staging Table assegura que o pipeline possa rodar múltiplas vezes no mesmo período sem corromper ou duplicar o histórico analítico do Data Warehouse.
*   **Green Computing:** O uso do Cron nativo em substituição a um orquestrador ativo removeu o custo computacional ocioso de 24 horas por dia para apenas 5 segundos por semana.

