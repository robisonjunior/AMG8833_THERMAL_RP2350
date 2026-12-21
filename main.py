# Firmware MicroPython para Raspberry Pi Pico 2 W (RP2350) na Pico Breadboard Kit Plus (EP-0172).
# Integra o sensor termico AMG8833 (8x8, I2C1), LCD ST7796S (SPI0, 480x320 fisico) e touch GT911 (I2C0)
# para deteccao de presenca com baseline dinamico, histerese temporal e visualizacao em tela cheia.

from machine import Pin, SPI, I2C, PWM, freq
from st7796 import ST7796
import framebuf
import micropython
import uctypes
import gc
import time

# Eleva o clock do RP2350 para 200 MHz visando manter a taxa de quadros e a varredura SPI estaveis
freq(200_000_000)

# Configuracao de I/Os da placa EP-0172: GP12 forcado em 0 para manter o LED RGB desligado;
# GP16 (led_d1) atua como heartbeat do loop; GP17 (led_d2) sinaliza presenca confirmada.
Pin(12, Pin.OUT, value=0)
led_d1 = Pin(16, Pin.OUT, value=0)
led_d2 = Pin(17, Pin.OUT, value=0)  # Indica PRESENCA CONFIRMADA (saida de teste)

# Buzzer em PWM no GP13, iniciado em duty 0 para evitar ruido na inicializacao
buzzer = PWM(Pin(13))
buzzer.duty_u16(0)

def bip(f=1900, ms=18):
    """Emite um pulso sonoro curto e bloqueante no buzzer."""
    buzzer.freq(f)
    buzzer.duty_u16(14000)
    time.sleep_ms(ms)
    buzzer.duty_u16(0)

# Barramento SPI0 a 60 MHz para o controlador ST7796S
spi = SPI(0, baudrate=60_000_000, polarity=0, phase=0, sck=Pin(2), mosi=Pin(3), miso=Pin(4))
tft = ST7796(spi, cs=Pin(5), dc=Pin(6), rst=Pin(7))

# Sequencia de reset e liberacao do pino INT para habilitar o controlador capacitivo GT911
tp_rst = Pin(10, Pin.OUT, value=0)
tp_int = Pin(11, Pin.OUT, value=0)
time.sleep_ms(50)
tp_rst(1)
time.sleep_ms(10)
tp_int.init(Pin.IN)
time.sleep_ms(100)

# Barramento I2C0 dedicado ao touch GT911; detecta endereco padrao (0x5D ou 0x14)
i2c0 = I2C(0, sda=Pin(8), scl=Pin(9), freq=400_000)
devs0 = i2c0.scan()
GT911_ADDR = 0x5D if 0x5D in devs0 else (0x14 if 0x14 in devs0 else None)

# --- AMG8833 no I2C1 (SDA=GP14, SCL=GP15) ---
i2c1 = I2C(1, sda=Pin(14), scl=Pin(15), freq=400_000)
devs1 = i2c1.scan()
# Prioriza 0x69 (padrao do modulo) com fallback para 0x68
AMG_ADDR = 0x69 if 0x69 in devs1 else (0x68 if 0x68 in devs1 else 0x69)

def _twos_comp_12(val):
    """Converte inteiro sem sinal de 12 bits em complemento de dois (temperatura negativa)."""
    return val - 0x1000 if (val & 0x0800) else val

def init_amg8833():
    """Configura o AMG8833 em modo normal, executa reset inicial e define taxa de 10 FPS."""
    i2c1.writeto_mem(AMG_ADDR, 0x00, b"\x00")  # Modo normal
    time.sleep_ms(50)
    i2c1.writeto_mem(AMG_ADDR, 0x01, b"\x3F")  # Reset inicial
    time.sleep_ms(50)
    i2c1.writeto_mem(AMG_ADDR, 0x02, b"\x00")  # 10 FPS
    time.sleep_ms(100)

init_amg8833()

def ler_termistor_amg():
    """Le a temperatura interna do termistor do AMG8833 (resolucao de 0,0625 C)."""
    raw = i2c1.readfrom_mem(AMG_ADDR, 0x0E, 2)
    return _twos_comp_12(raw[0] | (raw[1] << 8)) * 0.0625

def ler_amg8833_8x8():
    """Le os 64 pixels (128 bytes em blocos de 16) e retorna temperaturas em graus Celsius."""
    dados = bytearray(128)
    for off in range(0, 128, 16):
        dados[off:off + 16] = i2c1.readfrom_mem(AMG_ADDR, 0x80 + off, 16)
    return [_twos_comp_12(dados[i * 2] | (dados[i * 2 + 1] << 8)) * 0.25 for i in range(64)]

# --- PARAMETROS RECALIBRADOS DO CALCULO DE PRESENCA ---
DELTA_TEMP_C     = 2.5      # Graus acima da base para considerar pixel quente
MIN_PIXELS_QUENT = 7        # Minimo de pixels (de 64) acima do limiar
TEMPO_LIGAR_MS   = 10_000   # 10 s continuos para confirmar presenca
TEMPO_DESLIG_MS  = 10_000   # 10 s sem presenca para desativar

def analisar_presenca(grade8x8):
    """Calcula a temperatura de fundo (media dos 20 pixels mais frios), limiar e contagem quente."""
    ordenada = sorted(grade8x8)
    # Media dos 20 pixels mais baixos: evita que o corpo ocupe a mediana inteira
    t_fundo = sum(ordenada[:20]) / 20.0
    limiar = t_fundo + DELTA_TEMP_C
    px_quentes = 0
    for t in grade8x8:
        if t >= limiar:
            px_quentes += 1
    return t_fundo, limiar, px_quentes

def interpolar_grade_ret(grade8x8, nx=24, ny=16):
    """Aplica interpolacao bilinear para expandir a matriz 8x8 em uma grade retangular nx por ny."""
    # nx=24 (cel_x=10 -> 240 px) e ny=16 (cel_y=8 -> 128 px) = tela cheia widescreen
    out = [0.0] * (nx * ny)
    esc_x = 7.0 / (nx - 1)
    esc_y = 7.0 / (ny - 1)
    for ry in range(ny):
        gy = ry * esc_y
        y0 = int(gy)
        y1 = y0 + 1 if y0 < 7 else 7
        fy = gy - y0
        row0 = y0 * 8
        row1 = y1 * 8
        base_out = ry * nx
        for rx in range(nx):
            gx = rx * esc_x
            x0 = int(gx)
            x1 = x0 + 1 if x0 < 7 else 7
            fx = gx - x0

            # Amostra os 4 vizinhos na grade 8x8 original
            v00 = grade8x8[row0 + x0]
            v10 = grade8x8[row0 + x1]
            v01 = grade8x8[row1 + x0]
            v11 = grade8x8[row1 + x1]

            # Interpolacao horizontal superior/inferior e vertical final
            top = v00 + (v10 - v00) * fx
            bot = v01 + (v11 - v01) * fx
            out[base_out + rx] = top + (bot - top) * fy
    return out

# Framebuffer logico em paisagem (240x160 RGB565), escalado 2x para 480x320 fisicos no envio SPI
W, H = 240, 160
buf = bytearray(W * H * 2)
fb = framebuf.FrameBuffer(buf, W, H, framebuf.RGB565)
linha_320 = bytearray(320 * 2)

def rgb565_swapped(r, g, b):
    """Converte RGB 8 bits para RGB565 com bytes invertidos (big-endian) para o barramento SPI."""
    r = 255 if r > 255 else (0 if r < 0 else r)
    g = 255 if g > 255 else (0 if g < 0 else g)
    b = 255 if b > 255 else (0 if b < 0 else b)
    c = ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)
    return ((c & 0xFF) << 8) | (c >> 8)

def cor_termica(temp, t_min, t_max):
    """Mapeia uma temperatura normalizada entre t_min e t_max para paleta azul-ciano-verde-amarelo-vermelho."""
    if t_max <= t_min:
        n = 0.5
    else:
        n = (temp - t_min) / (t_max - t_min)
        n = 0.0 if n < 0.0 else (1.0 if n > 1.0 else n)

    if n < 0.25:
        k = n / 0.25
        return rgb565_swapped(0, int(255 * k), 255)
    elif n < 0.50:
        k = (n - 0.25) / 0.25
        return rgb565_swapped(0, 255, int(255 * (1.0 - k)))
    elif n < 0.75:
        k = (n - 0.50) / 0.25
        return rgb565_swapped(int(255 * k), 255, 0)
    else:
        k = (n - 0.75) / 0.25
        return rgb565_swapped(255, int(255 * (1.0 - k)), 0)

# Paleta pre-calculada da interface (RGB565 byte-swapped)
C_BG      = rgb565_swapped(10, 15, 25)
C_BARRA   = rgb565_swapped(18, 26, 42)
C_AZUL    = rgb565_swapped(35, 135, 255)
C_CIANO   = rgb565_swapped(60, 230, 255)
C_VERDE   = rgb565_swapped(45, 225, 115)
C_AMARELO = rgb565_swapped(255, 215, 45)
C_VERM    = rgb565_swapped(220, 45, 55)
C_CINZA   = rgb565_swapped(150, 165, 185)
C_BRANCO  = rgb565_swapped(245, 248, 252)

# Ponteiros diretos para acesso de baixo nivel na funcao Viper
PTR_FB    = uctypes.addressof(buf)
PTR_LINHA = uctypes.addressof(linha_320)

@micropython.viper
def extrair_coluna_rot180_2x(src_addr: int, dst_addr: int, col_x: int):
    """Extrai uma coluna rotacionada 180 graus e duplica verticalmente cada pixel (160 -> 320)."""
    src: ptr16 = ptr16(src_addr)
    dst: ptr16 = ptr16(dst_addr)
    d_idx: int = 0
    y: int = 159
    while y >= 0:
        px: int = src[y * 240 + col_x]
        dst[d_idx] = px
        dst[d_idx + 1] = px
        d_idx += 2
        y -= 1

def enviar_tela():
    """Transmite o framebuffer completo para o ST7796S duplicando cada coluna na horizontal (240 -> 480)."""
    tft.set_window(0, 0, 319, 479)
    tft.dc(1)
    tft.cs(0)
    for x in range(240):
        extrair_coluna_rot180_2x(PTR_FB, PTR_LINHA, x)
        spi.write(linha_320)
        spi.write(linha_320)
    tft.cs(1)

# --- TOUCH GT911 ---
ultimo_toque_ms = 0
toque_ativo_ant = False

def ler_toque_240x160():
    """Le o registrador de status do GT911, converte coordenadas para 240x160 e aplica debounce."""
    global toque_ativo_ant, ultimo_toque_ms
    if not GT911_ADDR:
        return None
    st = i2c0.readfrom_mem(GT911_ADDR, 0x814E, 1, addrsize=16)[0]
    if st & 0x80:
        n = st & 0x0F
        pt = None
        if n > 0:
            d = i2c0.readfrom_mem(GT911_ADDR, 0x8150, 4, addrsize=16)
            raw_x = d[0] | (d[1] << 8)
            raw_y = d[2] | (d[3] << 8)
            # Remapeia e escala os eixos para alinhar o toque com a orientacao rotacionada do LCD
            tx = max(0, min(239, raw_y >> 1))
            ty = 159 - max(0, min(159, raw_x >> 1))
            pt = (tx, ty)
        # Limpa o flag de buffer pronto do GT911 apos a leitura
        i2c0.writeto_mem(GT911_ADDR, 0x814E, b'\x00', addrsize=16)

        agora = time.ticks_ms()
        if pt and not toque_ativo_ant and time.ticks_diff(agora, ultimo_toque_ms) > 150:
            ultimo_toque_ms = agora
            toque_ativo_ant = True
            bip(2000, 14)
            return pt
        if not pt:
            toque_ativo_ant = False
    return None

def em_caixa(pt, x, y, w, h):
    """Verifica se o ponto (x, y) esta dentro do retangulo definido."""
    if not pt:
        return False
    return (x <= pt[0] <= x + w) and (y <= pt[1] <= y + h)

def botao_fino(x, y, w, h, rotulo, cor_fundo, cor_texto=C_BRANCO):
    """Desenha um botao retangular compacto com borda e texto centralizado."""
    fb.fill_rect(x, y, w, h, cor_fundo)
    fb.rect(x, y, w, h, C_BRANCO)
    tx = x + max(2, (w - len(rotulo) * 8) // 2)
    ty = y + max(1, (h - 8) // 2)
    fb.text(rotulo, tx, ty, cor_texto)

def imprimir_grade_thonny(grade, t_therm, t_fundo, limiar, px_quentes, presenca_ativa):
    """Imprime o resumo de telemetria e a matriz 8x8 formatada no console serial."""
    print("\nAMG8833 8x8 | Term:{:.2f}C | Fundo:{:.1f}C | Lim:{:.1f}C | PxQuentes:{}/64 | PRESENCA:{}".format(
        t_therm, t_fundo, limiar, px_quentes, "SIM" if presenca_ativa else "NAO"
    ))
    for r in range(8):
        print(" ".join("{:5.1f}".format(grade[r * 8 + c]) for c in range(8)))

# Estados de exibicao, cache da ultima leitura e temporizador de log serial
escala_auto = True
ultima_grade = None
ultimo_therm = 0.0
ultimo_calc = (0.0, 0.0, 0)
t_log = 0

# Estado da maquina de presenca (com histerese temporal de ativacao e desativacao)
presenca_ativa = False
inicio_deteccao_ms = None
ultima_vez_visto_ms = time.ticks_ms()

while True:
    agora = time.ticks_ms()
    pt = ler_toque_240x160()

    # Trata toques nos botoes da barra inferior (y = 142..159)
    if pt and em_caixa(pt, 2, 142, 66, 17):
        escala_auto = not escala_auto
    elif pt and em_caixa(pt, 72, 142, 74, 17):
        if ultima_grade:
            imprimir_grade_thonny(
                ultima_grade, ultimo_therm,
                ultimo_calc[0], ultimo_calc[1], ultimo_calc[2],
                presenca_ativa
            )

    fb.fill(C_BG)

    try:
        grade = ler_amg8833_8x8()
        t_therm = ler_termistor_amg()
        t_fundo, limiar, px_quentes = analisar_presenca(grade)

        ultima_grade = grade
        ultimo_therm = t_therm
        ultimo_calc = (t_fundo, limiar, px_quentes)

        # Logica temporal de presenca (10s para ligar, 10s para desativar)
        condicao_instantanea = (px_quentes >= MIN_PIXELS_QUENT)
        if condicao_instantanea:
            ultima_vez_visto_ms = agora
            if not presenca_ativa:
                if inicio_deteccao_ms is None:
                    inicio_deteccao_ms = agora
                elif time.ticks_diff(agora, inicio_deteccao_ms) >= TEMPO_LIGAR_MS:
                    presenca_ativa = True
                    bip(2400, 40)
        else:
            inicio_deteccao_ms = None
            if presenca_ativa and time.ticks_diff(agora, ultima_vez_visto_ms) >= TEMPO_DESLIG_MS:
                presenca_ativa = False
                bip(1400, 40)

        # Reflete o estado confirmado de presenca no LED D2 (GP17)
        led_d2.value(1 if presenca_ativa else 0)

        t_max_val = max(grade)
        t_min_val = min(grade)
        t_ctr_val = grade[27]  # Pixel central aproximado da grade 8x8

        # 1. AREA CENTRAL EM TELA CHEIA (240x128 px, de y=14 ate y=141)
        nx, ny = 24, 16
        cel_x, cel_y = 10, 8
        oy = 14
        t_min = t_min_val if escala_auto else 20.0
        t_max = t_max_val if escala_auto else 35.0
        img_interp = interpolar_grade_ret(grade, nx, ny)

        for r in range(ny):
            base_idx = r * nx
            py = oy + r * cel_y
            for c in range(nx):
                val = img_interp[base_idx + c]
                fb.fill_rect(c * cel_x, py, cel_x, cel_y, cor_termica(val, t_min, t_max))

        # Mira central discreta (CTR) sobre a imagem termica
        fb.hline(115, 78, 11, C_BRANCO)
        fb.vline(120, 73, 11, C_BRANCO)

        # 2. BARRA SUPERIOR FINA (y = 0..13)
        fb.fill_rect(0, 0, 240, 14, C_BARRA)
        fb.text("MAX:{:.1f}".format(t_max_val), 2, 3, C_VERM)
        fb.text("FND:{:.1f}".format(t_fundo), 70, 3, C_CIANO)
        fb.text("PX:{:02d}".format(px_quentes), 138, 3, C_AMARELO)
        fb.text("AUT" if escala_auto else "FIX", 214, 3, C_VERDE)

        # 3. BARRA INFERIOR FINA (y = 142..159)
        fb.fill_rect(0, 142, 240, 18, C_BARRA)
        botao_fino(2, 143, 66, 16, "ESCALA", C_AZUL)
        botao_fino(72, 143, 74, 16, "PRINT 8X8", C_VERDE, C_BG)

        # Indicador visual de presenca / contagem regressiva de confirmacao
        if presenca_ativa:
            fb.fill_rect(150, 143, 88, 16, C_VERDE)
            fb.text("PRES: SIM", 158, 147, C_BG)
        elif inicio_deteccao_ms is not None:
            seg = max(0, (TEMPO_LIGAR_MS - time.ticks_diff(agora, inicio_deteccao_ms)) // 1000)
            fb.fill_rect(150, 143, 88, 16, C_AMARELO)
            fb.text("CONF: {}s".format(seg), 160, 147, C_BG)
        else:
            fb.fill_rect(150, 143, 88, 16, C_VERM)
            fb.text("PRES: NAO", 158, 147, C_BRANCO)

        # Log periodico a cada 2 segundos no console serial
        if time.ticks_diff(agora, t_log) >= 2000:
            t_log = agora
            imprimir_grade_thonny(grade, t_therm, t_fundo, limiar, px_quentes, presenca_ativa)

    except Exception as e:
        # Exibe diagnostico basico na tela caso ocorra falha na leitura I2C do AMG8833
        fb.fill_rect(0, 0, 240, 14, C_BARRA)
        fb.text("ERRO AMG8833", 6, 3, C_VERM)
        fb.text(str(e)[:28], 6, 40, C_AMARELO)
        fb.fill_rect(0, 142, 240, 18, C_BARRA)
        botao_fino(2, 143, 66, 16, "ESCALA", C_AZUL)

    enviar_tela()
    led_d1.value(not led_d1.value())
    time.sleep_ms(30)