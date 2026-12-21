from machine import Pin, SPI
import time
import struct

class ST7796:
    def __init__(self, spi, cs, dc, rst, width=320, height=480):
        self.spi = spi
        self.cs = cs
        self.dc = dc
        self.rst = rst
        self.width = width
        self.height = height
        self.cs.init(Pin.OUT, value=1)
        self.dc.init(Pin.OUT, value=0)
        self.rst.init(Pin.OUT, value=1)
        self.reset()
        self.init_display()

    def write_cmd(self, cmd):
        self.cs(0)
        self.dc(0)
        self.spi.write(bytearray([cmd]))
        self.cs(1)

    def write_data(self, data):
        self.cs(0)
        self.dc(1)
        self.spi.write(data)
        self.cs(1)

    def reset(self):
        self.rst(1)
        time.sleep_ms(50)
        self.rst(0)
        time.sleep_ms(100)
        self.rst(1)
        time.sleep_ms(150)

    def init_display(self):
        self.write_cmd(0x01)  # Software Reset
        time.sleep_ms(120)
        self.write_cmd(0x11)  # Sleep Out
        time.sleep_ms(120)

        self.write_cmd(0xF0)  # Command Set Control (habilita comandos estendidos ST7796)
        self.write_data(b'\xC3')
        self.write_cmd(0xF0)
        self.write_data(b'\x96')

        self.write_cmd(0x36)  # MADCTL (orientação e ordem BGR)
        self.write_data(b'\x48')

        self.write_cmd(0x3A)  # Pixel Format: 16-bit RGB565
        self.write_data(b'\x55')

        self.write_cmd(0xB4)  # Display Inversion Control
        self.write_data(b'\x01')

        self.write_cmd(0xB6)  # Display Function Control
        self.write_data(b'\x80\x02\x3B')

        self.write_cmd(0xE8)  # Display Output Ctrl Adjust
        self.write_data(b'\x40\x8A\x00\x00\x29\x19\xA5\x33')

        self.write_cmd(0xC1)  # Power Control 2
        self.write_data(b'\x06')
        self.write_cmd(0xC2)  # Power Control 3
        self.write_data(b'\xA7')
        self.write_cmd(0xC5)  # VCOM Control
        self.write_data(b'\x18')

        self.write_cmd(0xF0)  # Trava comandos estendidos
        self.write_data(b'\x3C')
        self.write_cmd(0xF0)
        self.write_data(b'\x69')

        time.sleep_ms(120)
        self.write_cmd(0x21)  # Display Inversion ON
        self.write_cmd(0x29)  # Display ON
        time.sleep_ms(50)

    def set_window(self, x0, y0, x1, y1):
        self.write_cmd(0x2A)
        self.write_data(struct.pack(">HH", x0, x1))
        self.write_cmd(0x2B)
        self.write_data(struct.pack(">HH", y0, y1))
        self.write_cmd(0x2C)

    def fill_rect(self, x, y, w, h, color):
        self.set_window(x, y, x + w - 1, y + h - 1)
        chunk = struct.pack(">H", color) * 512
        total = w * h
        self.cs(0)
        self.dc(1)
        while total > 0:
            n = min(total, 512)
            self.spi.write(chunk[:n * 2])
            total -= n
        self.cs(1)

    def fill(self, color):
        self.fill_rect(0, 0, self.width, self.height, color)