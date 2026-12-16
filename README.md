# Invoice Agent

[![tests](https://github.com/GerardoValpuesta/invoice-agent/actions/workflows/tests.yml/badge.svg)](https://github.com/GerardoValpuesta/invoice-agent/actions/workflows/tests.yml)

Un agente que lee facturas (CFDI en XML y PDF), extrae sus datos, los valida con código y envía las dudosas a revisión humana. Todo corre en local con `gemma4:e4b` sobre Ollama: con la configuración por defecto, ninguna factura sale del equipo.

La regla central: **el modelo extrae, el código decide.**

![Demo: una factura correcta se aprueba sola y otra con el total mal va a revisión humana](docs/demo.gif)

```mermaid
flowchart LR
    X[CFDI XML] --> P[Parser, sin IA]
    F[PDF] --> M[Modelo local]
    P --> V{Reglas en Python}
    M --> V
    V -->|sin problemas| A[Aprobada]
    V -->|alguna duda o duplicado| H[Revisión humana]
    H --> A
    H --> R[Rechazada]
```

## Resultados en breve

| Qué se probó | Datos | Resultado |
|---|---|---|
| Parser y reglas sobre CFDI | 88 XML **reales** | 67 de ingreso procesados sin errores; 21 que no eran de ingreso (17 pagos, 4 nóminas), rechazados |
| Extracción con IA desde PDF | 50 PDF **sintéticos** | 100% de precisión por campo, 1.1 s por factura (p50) |

La extracción con IA **todavía no se ha medido con PDF reales**. Detalle y advertencias en [Resultados medidos](#resultados-medidos).

## Qué incluye

- Ingesta de XML (parser de la librería estándar, sin IA) y PDF (pypdf + modelo local).
- Reglas de validación en Python: campos faltantes, suma del total, montos negativos, fecha futura, moneda, duplicados, y que los montos extraídos aparezcan en el texto del PDF.
- Cola de revisión humana con aprobar / rechazar.
- Auditoría en SQLite, de solo agregado.
- Agente de consultas con tool calling y servidor MCP con las mismas herramientas.
- Trazas por ejecución: pasos, errores, tokens, latencia y costo configurable.
- Dashboard web de una página.
- Evals contra facturas sintéticas con respuesta conocida.

## Requisitos

- Windows 11, Python 3.12.
- [Ollama](https://ollama.com) en ejecución, con el modelo `gemma4:e4b`.

## Cómo ejecutarlo (PowerShell)

Instalación, una sola vez:

```powershell
cd C:\path\to\invoice-agent
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Levantar la aplicación:

```powershell
.\.venv\Scripts\python.exe -m invoice_agent.api
```

Abrir http://127.0.0.1:8000 y subir los archivos de la carpeta `samples\`:

| Archivo | Resultado esperado |
|---|---|
| `invoice-ok.xml` | `approved` |
| `invoice-ok.pdf` | `approved` |
| `invoice-bad-total.xml` | `review` (el total no suma) |
| `invoice-bad-total.pdf` | `review` (el total no suma) |

Se detiene con `Ctrl+C`. Los datos quedan en `data\invoices.db`.

Tests (no necesitan Ollama):

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

Evals (necesitan Ollama; usan una base temporal y sobrescriben `evals\results.json`):

```powershell
.\.venv\Scripts\python.exe evals\run_evals.py
```

Con Docker (Ollama sigue corriendo en Windows):

```powershell
docker compose up --build
```

## Servidor MCP

Transporte stdio, tres herramientas de solo lectura: `search_invoices`, `get_invoice`, `sum_totals`. Configuración para un cliente MCP:

```json
{
  "mcpServers": {
    "invoice-agent": {
      "command": "C:\\path\\to\\invoice-agent\\.venv\\Scripts\\python.exe",
      "args": ["-m", "invoice_agent.mcp_server"],
      "cwd": "C:\\path\\to\\invoice-agent"
    }
  }
}
```

## Formato XML aceptado

Se aceptan CFDI 3.3 y 4.0 de ingreso (`TipoDeComprobante` I) y este esquema propio y simple:

```xml
<invoice>
  <number>F-2025-0001</number>
  <vendor>Papeleria Norte SA</vendor>
  <date>2025-07-22</date>
  <currency>MXN</currency>
  <subtotal>1000.00</subtotal>
  <tax>160.00</tax>
  <total>1160.00</total>
</invoice>
```

## Configuración

Variables de entorno, todas opcionales:

| Variable | Valor por defecto | Qué hace |
|---|---|---|
| `OLLAMA_URL` | `http://127.0.0.1:11434` | Dirección de Ollama |
| `OLLAMA_MODEL` | `gemma4:e4b` | Modelo a usar |
| `INVOICE_DB` | `data\invoices.db` | Archivo SQLite |
| `PORT` | `8000` | Puerto web |
| `COST_PER_INPUT_TOKEN` | `0` | Precio por token de entrada, para estimar costos |
| `COST_PER_OUTPUT_TOKEN` | `0` | Precio por token de salida |

## Resultados medidos

Corrida del 16 de diciembre de 2026, `gemma4:e4b` (8B, Q4_K_M), RTX 5060 Ti 16 GB, Windows 11, semilla 42. **N = 100** facturas sintéticas (50 XML y 50 PDF en tres diseños), 30 con un error inyectado (total incorrecto, número faltante, fecha futura, impuesto negativo o moneda no soportada). El detalle está en [`evals/results.json`](evals/results.json).

| Métrica | XML (n=50) | PDF (n=50) | Total (n=100) |
|---|---|---|---|
| Precisión por campo | 100% | 100% | 100% |
| Facturas con todos los campos correctos | 50/50 | 50/50 | 100/100 |
| Enrutamiento correcto (approved / review) | 50/50 | 50/50 | 100/100 |
| Aprobaciones indebidas | 0 | 0 | 0 |
| Fallos de ejecución | 0 | 0 | 0 |
| Latencia p50 | 0.005 s | 1.10 s | 0.48 s |
| Latencia p95 | 0.007 s | 1.16 s | 1.15 s |
| Tokens de entrada | 0 | 12,186 | 12,186 |
| Tokens de salida | 0 | 5,100 | 5,100 |

La latencia excluye la carga inicial del modelo en memoria.

### Cómo leer estos números

- Los PDF son sintéticos, cortos, de una página, con texto limpio y tres diseños conocidos. **El 100% vale para este conjunto y no predice la precisión sobre facturas reales.**
- El conjunto también se usó durante el desarrollo: una corrida previa de 8 facturas mostró que el modelo devolvía `21,528.28` con separador de miles, y se corrigió en código antes de la corrida de 100. No es un conjunto de prueba independiente.
- El XML no usa el modelo; su 100% mide el parser y las reglas.
- Las evals miden extracción y enrutamiento. El agente de consultas no tiene evals: se verificó manualmente.

### CFDI reales

88 XML reales de un conjunto privado que no se publica. Este camino **no usa el modelo**: mide el parser y las reglas. El script solo imprime y guarda conteos ([`evals/real_results.json`](evals/real_results.json)).

| Tipo de CFDI | Cantidad | Resultado |
|---|---|---|
| Ingreso (I) | 67 | 67 leídos y aprobados por las reglas, 0 errores |
| Pago (P) | 17 | Rechazados: no son facturas de ingreso |
| Nómina (N) | 4 | Rechazados: no son facturas de ingreso |

"Aprobado" significa que pasó las reglas; no hubo una revisión manual independiente de los 67. Ninguno activó la cola de revisión, así que ese camino está cubierto por tests y por las evals sintéticas.

Para repetirlo con otra carpeta:

```powershell
.\.venv\Scripts\python.exe evals\run_real_evals.py C:\path\to\cfdis
```

## Limitaciones conocidas

- No hay OCR: un PDF escaneado (sin capa de texto) se rechaza.
- Montos solo en formato `1,234.56`. El formato `1.234,56` no se interpreta.
- Sin líneas de detalle. En CFDI se restan descuentos y retenciones; si las retenciones superan los impuestos trasladados, la factura va a revisión. Los CFDI que no son de ingreso se rechazan. Monedas: MXN, USD y EUR.
- El control de "el monto aparece en el texto" no comprueba que aparezca *en el campo correcto*. Si el modelo intercambia dos valores que existen en el documento, solo lo detectan las demás reglas.
- El proveedor y la fecha extraídos de un PDF no se contrastan contra el texto.
- Los duplicados de CFDI se detectan por el UUID fiscal: la copia va a revisión y no se puede aprobar si otra con el mismo UUID ya está aprobada.
- Sin UUID (PDF o XML que no es CFDI), la detección de duplicados compara número y proveedor de forma exacta y solo avisa.
- El agente puede elegir una herramienta equivocada o redactar mal una respuesta. Es de solo lectura: no puede aprobar ni modificar nada.
- Sin usuarios ni autenticación: está pensado para `127.0.0.1`. No debe exponerse a una red.
- La auditoría es de solo agregado a nivel de aplicación (triggers); quien tenga acceso al archivo `.db` puede alterarla.
- Un archivo que no se puede leer no crea factura: queda registrado como error en las trazas.

