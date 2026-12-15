"""Hello: a minimal example app.

Shows which controls are held, the last few presses, and the last touch.
Copy this folder to start a new app. The launcher finds it automatically.

Conventions an app follows:
  * Lives in apps/<folder>/app.py and is run as its own process.
  * Sets NAME near the top (this is the label in the menu).
  * Gets the screen from hardware.open_screen() and the buttons from
    hardware.Controls(). Never touches GPIO directly.
  * Holding A + B for 1.5 seconds quits it (built into Controls).
  * On a laptop (no GPIO), ESC quits.
"""

NAME = "Hello"

import pygame

import hardware


def main():
    screen = hardware.open_screen("Hello")
    controls = hardware.Controls()
    clock = pygame.time.Clock()

    w, h = screen.get_size()
    big = pygame.font.Font(None, int(h * 0.10))
    small = pygame.font.Font(None, int(h * 0.055))

    history = []
    last_touch = None

    running = True
    while running:
        for name in controls.get_events():
            history = (history + [name])[-6:]
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                running = False
            elif event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                running = False
            elif event.type == pygame.MOUSEBUTTONDOWN:
                last_touch = event.pos

        screen.fill((16, 18, 24))
        screen.blit(big.render("Hello", True, (235, 235, 240)), (40, 30))

        # Held state: a filled dot for each control that is down right now.
        x = 40
        for name in hardware.PINS:
            held = controls.is_down(name)
            pygame.draw.circle(screen, (217, 119, 87) if held else (60, 64, 78),
                               (x + 30, int(h * 0.30)), 28)
            label = small.render(name, True, (150, 155, 170))
            screen.blit(label, (x + 30 - label.get_width() // 2, int(h * 0.30) + 40))
            x += int(w * 0.13)

        text = "Recent: " + "  ".join(history) if history else "Press a button..."
        screen.blit(small.render(text, True, (235, 235, 240)), (40, int(h * 0.55)))
        touch = "Touch: %d, %d" % last_touch if last_touch else "Touch: tap the screen"
        screen.blit(small.render(touch, True, (150, 155, 170)), (40, int(h * 0.65)))
        hint = "Hold A + B for 1.5 seconds to return to the menu"
        screen.blit(small.render(hint, True, (150, 155, 170)), (40, int(h * 0.88)))

        pygame.display.flip()
        clock.tick(30)

    controls.close()
    pygame.quit()


if __name__ == "__main__":
    main()
