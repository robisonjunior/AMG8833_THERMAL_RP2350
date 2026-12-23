# Detector Térmico de Presença com AMG8833 e Raspberry Pi Pico 2 W

Sistema embarcado de detecção de presença humana baseado em imagem térmica infravermelha (`8×8` pixels), desenvolvido em **MicroPython** para o **Raspberry Pi Pico 2 W (RP2350)** montado na placa **Pico Breadboard Kit Plus (EP-0172)** com display LCD **ST7796S (`480×320`)** e touch capacitivo **GT911**.

O projeto combina cálculo de temperatura de fundo dinâmica (*baseline*), contagem de pixels ativos acima de um limiar relativo e filtragem temporal com histerese, visando aplicações de automação residencial (como controle de ar-condicionado e iluminação) sem invadir a privacidade.

https://pt.aliexpress.com/item/1005008737682316.html?spm=a2g0o.order_list.order_list_main.98.7a4bcaa4AgSXTP&gatewayAdapt=glo2bra
---

## Visão Geral e Recursos

- **Interface em Tela Cheia:** Renderização térmica interpolada (`24×16`) ocupando toda a largura útil do display (`240×128` lógicos, escalados `2×` via `@micropython.viper` para `480×256` físicos), acompanhada de barras superior e inferior compactas.
- **Escala de Cores Dinâmica ou Fixa:** Alternância via toque na tela entre modo automático (`AUT`: `min`–`max` do quadro) e modo fixo (`FIX`: `20,0 °C`–`35,0 °C`).
- **Cálculo de Fundo Dinâmico (*Baseline*):** Estima a temperatura ambiente da cena pela média dos **20 pixels mais frios** da matriz `8×8`, reduzindo a distorção causada tanto por janelas/paredes frias quanto pela presença do corpo ocupando boa parte do quadro.
- **Detecção com Histerese Temporal:** Exige uma quantidade mínima de pixels ativos por **10 segundos contínuos** para confirmar presença e **10 segundos** sem detecção para desativar (configurável em milissegundos para uso real, ex.: `300_000 ms` = 5 min).
- **Feedback Visual e Sonoro:**
  - Status em tempo real na barra inferior (`PRES: NAO`, `CONF: Xs`, `PRES: SIM`).
  - Saída física de teste no **LED D2 (`GP17`)**.
  - Alertas sonoros no buzzer PWM (`GP13`) ao confirmar/encerrar presença ou tocar nos botões.
- **Telemetria Serial:** Impressão formatada da matriz `8×8` e dos parâmetros de cálculo no console (Thonny) a cada 2 segundos ou sob demanda pelo botão **`PRINT 8X8`**.

---

## Hardware Utilizado

| Componente | Especificação / Interface | Pinos no Pico 2 W (RP2350) |
| :--- | :--- | :--- |
| **Microcontrolador** | Raspberry Pi Pico 2 W (RP2350, clock 200 MHz) | Placa base **EP-0172** |
| **Sensor Térmico** | Panasonic **AMG8833** (`8×8` pixels, I2C `0x69`/`0x68`) | `I2C1`: `SDA = GP14`, `SCL = GP15` |
| **Display LCD** | **ST7796S** (`480×320` físico, RGB565, SPI0 a 60 MHz) | `SCK = GP2`, `MOSI = GP3`, `MISO = GP4`, `CS = GP5`, `DC = GP6`, `RST = GP7` |
| **Touch Capacitivo** | **GT911** (I2C0 `0x5D`/`0x14`) | `SDA = GP8`, `SCL = GP9`, `TPRST = GP10`, `TPINT = GP11` |
| **Indicadores / Buzzer** | LED RGB (desligado), LED D1 (*heartbeat*), LED D2 (presença), Buzzer PWM | `GP12` (RGB off), `GP16` (D1), `GP17` (D2), `GP13` (Buzzer) |

---

## Lógica de Detecção de Presença

A identificação não depende de um valor absoluto fixo de temperatura máxima (`MAX > X °C`), evitando falsos positivos em dias quentes ou por aquecimento do próprio sensor.

1. **Ordenação e Baseline (`t_fundo`):**
   Os 64 valores da matriz `8×8` são ordenados e tira-se a média dos **20 pixels mais frios**:
   $$\text{t\_fundo} = \frac{1}{20} \sum_{i=0}^{19} T_{\text{ordenada}}[i]$$
2. **Limiar Dinâmico (`limiar`):**
   $$\text{limiar} = \text{t\_fundo} + \Delta T$$
3. **Contagem de Pixels Ativos (`px_quentes`):**
   Conta-se quantos pixels da matriz atendem à condição $T \ge \text{limiar}$.
4. **Histerese Temporal:**
   - **Ativação:** `px_quentes >= MIN_PIXELS_QUENT` mantido por `TEMPO_LIGAR_MS`.
   - **Desativação:** `px_quentes < MIN_PIXELS_QUENT` mantido por `TEMPO_DESLIG_MS`.

### Parâmetros Configuráveis (`main.py`)

```python
DELTA_TEMP_C     = 2.5      # Graus acima da base para considerar pixel quente
MIN_PIXELS_QUENT = 7        # Minimo de pixels (de 64) acima do limiar
TEMPO_LIGAR_MS   = 10_000   # 10 s continuos para confirmar presenca
TEMPO_DESLIG_MS  = 10_000   # 10 s sem presenca para desativar (ex.: 300_000 = 5 min)
```

---

## Interface do Display (240×160 lógico → 480×320 físico)

- **Barra Superior (`y = 0..13`):**
  - `MAX`: Maior temperatura do quadro atual (°C).
  - `FND`: Temperatura de fundo calculada (°C).
  - `PX`: Quantidade de pixels quentes acima do limiar (`00`–`64`).
  - `AUT` / `FIX`: Modo de escala de cores ativo.
- **Área Central (`y = 14..141`):** Mapa de calor interpolado (`24×16` células de `10×8` px) com mira central (`+`) indicando o centro da matriz.
- **Barra Inferior (`y = 142..159`):**
  - Botão **`ESCALA`**: Alterna entre escala automática e fixa.
  - Botão **`PRINT 8X8`**: Imprime a matriz atual e os dados de calibração no console serial.
  - Indicador de estado: `PRES: NAO` (vermelho), `CONF: Xs` (amarelo) ou `PRES: SIM` (verde).

---

## Como Executar

1. Grave o firmware **MicroPython** compatível com o **Raspberry Pi Pico 2 W (RP2350)**.
2. Certifique-se de que o driver `st7796.py` está salvo na raiz do Pico 2 W.
3. Conecte o módulo **AMG8833** aos pinos `3V3`, `GND`, `GP14` (`SDA`) e `GP15` (`SCL`).
4. Abra o arquivo `main.py` no **Thonny**, salve-o na placa e execute.
5. Acompanhe os valores de `Fundo`, `Lim` e `PxQuentes` no Shell do Thonny para refinar `DELTA_TEMP_C` e `MIN_PIXELS_QUENT` de acordo com o ambiente de instalação.

---

## Limitações Conhecidas e Próximos Passos

- **Resolução `8×8` (AMG8833):** Ideal para detecção de presença parada, contagem de fluxo em portas e monitoramento térmico pontual. A distâncias maiores (~2 m), o corpo humano aparece como uma mancha difusa com menor contraste térmico devido à média espacial dentro de cada pixel (`~7,5° × 7,5°`).
- **Possíveis Upgrades de Hardware:**
  - **MLX90640 (`32×24` — 768 px, I2C `0x33`):** Disponível nas versões **BAB (`55° × 35°`)** para maior detalhe em bancada ou **BAA (`110° × 75°`)** para monitoramento amplo de ambientes.
  - **FLIR Lepton 2.5 (`80×60`) / 3.5 (`160×120`):** Câmeras térmicas de microbolômetro para silhuetas nítidas e inspeção profissional (requerem barramento SPI dedicado).
