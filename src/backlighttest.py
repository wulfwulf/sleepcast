from backlight import BacklightControl


def main():
    backlight = BacklightControl()

    print()
    print("Backlight test")
    print("  a = ON")
    print("  b = OFF")
    print("  q = quit")
    print()

    try:
        while True:
            command = input("> ").strip().lower()

            if command == "a":
                backlight.on()

            elif command == "b":
                backlight.off()

            elif command == "q":
                break

            else:
                print("Unknown command. Use a, b, or q.")

    except KeyboardInterrupt:
        print("\nExiting...")

    finally:
        backlight.close()


if __name__ == "__main__":
    main()
