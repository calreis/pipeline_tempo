import datetime
import os
import duckdb
import requests

# Inicialização das configurações via Variáveis de Ambiente
ENV = os.getenv("PIPELINE_ENV", "PROD")
DW_PATH = os.getenv("DW_PATH", "/app/dw/clima_data_warehouse.db")
PARQUET_DIR = os.getenv("PARQUET_DIR", "/app/dw/camada_raw")
LATITUDE = os.getenv("LOCAL_LATITUDE", "-23.551700")
LONGITUDE = os.getenv("LOCAL_LONGITUDE", "-46.633900")

os.makedirs(PARQUET_DIR, exist_ok=True)

def extrair_clima_semanal():
    print(f"[{datetime.datetime.now()}] [{ENV}] Coletando previsão SEMANAL da BrasilAPI...")
    url = f"https://brasilapi.com.br{LATITUDE}/{LONGITUDE}"
    response = requests.get(url)

    if response.status_code == 200:
        return response.json()
    else:
        raise Exception(f"Erro BrasilAPI ({response.status_code}): {response.text}")

def transformar_e_carregar(dados_brutos):
    print(f"[{datetime.datetime.now()}] Iniciando transformações analíticas...")

    cidade = dados_brutos.get("cidade", "Desconhecida")
    estado = dados_brutos.get("estado", "XX")
    atualizado_em = dados_brutos.get("atualizado_em", datetime.date.today().isoformat())

    registros = []
    for dia in dados_brutos.get("clima", []):
        registros.append((
            cidade,
            estado,
            dia["data"],       
            dia["condicao"],   
            dia["condicao_desc"], 
            int(dia["min"]),   
            int(dia["max"]),   
            int(dia["indice_uv"]), 
            atualizado_em,     
        ))

    # Conexão persistente com o Data Warehouse local no RAID 1
    con = duckdb.connect(DW_PATH)

    # 1. Camada Bronze: Staging Table temporária em memória RAM
    con.execute("""
        CREATE TEMP TABLE staging_clima_semanal (
            cidade VARCHAR, estado VARCHAR, data_previsao DATE, condicao VARCHAR, 
            condicao_desc VARCHAR, temp_min INT, temp_max INT, indice_uv INT, coletado_em VARCHAR
        )
    """)
    con.executemany("INSERT INTO staging_clima_semanal VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", registros)

    # 2. Camada Silver: Tabela Fato Definitiva (Histórico Consolidado)
    con.execute("""
        CREATE TABLE IF NOT EXISTS fato_previsao_clima (
            cidade VARCHAR, estado VARCHAR, data_previsao DATE, condicao VARCHAR, 
            condicao_desc VARCHAR, temp_min INT, temp_max INT, indice_uv INT, coletado_em VARCHAR
        )
    """)

    # Mecanismo de Idempotência: Limpa previsões antigas sobrepostas antes do novo lote
    con.execute("""
        DELETE FROM fato_previsao_clima 
        WHERE data_previsao IN (SELECT data_previsao FROM staging_clima_semanal)
    """)

    # Carga Incremental limpa
    con.execute("INSERT INTO fato_previsao_clima SELECT * FROM staging_clima_semanal")

    # 3. Exportação para Armazenamento Frio (Cold Storage) em Parquet Compactado
    data_hoje = datetime.datetime.now().strftime("%Y-%m-%d")
    con.execute(f"""
        COPY fato_previsao_clima TO '{PARQUET_DIR}/historico_clima_{data_hoje}.parquet' (FORMAT PARQUET)
    """)

    con.close()
    print("📋 Data Warehouse atualizado com sucesso e salvo em Parquet no RAID 1!")

if __name__ == "__main__":
    try:
        dados = extrair_clima_semanal()
        transformar_e_carregar(dados)
    except Exception as e:
        print(f"❌ Falha crítica no Pipeline: {e}")

