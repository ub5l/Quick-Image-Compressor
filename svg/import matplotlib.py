import matplotlib.pyplot as plt
def setup_grid(title, xmin, xmax, ymin, ymax):
    plt.figure(figsize=(6, 6))
    plt.xlim(xmin, xmax)
    plt.ylim(ymin, ymax)
    plt.xticks(range(xmin, xmax + 1))
    plt.yticks(range(ymin, ymax + 1))
    plt.grid(True, which='both', linestyle='--', linewidth=0.5)
    plt.gca().set_aspect('equal', adjustable='box')
    plt.title(title)
    plt.xlabel("X")
    plt.ylabel("Y")

setup_grid("my shapes", -8, 8, -8, 8)
plt.plot(3, 3, 'ro', label="Point")
plt.text(3.2, 3.2, "(3, 3)")

plt.plot(2, 2, 'ro', label="Point")
plt.text(2.2, 2.2, "(2, 2)")

plt.plot(-3.5, -3.5, 'ro', label="Point")
plt.text(-3.3, -3.2, "(-3.5, -3.5)")

plt.plot(6, 5, 'ro', label="Point")
plt.text(6.2, 5.2, "(6, 5)")

plt.plot(7, 7, 'ro', label="Point")
plt.text(7.2, 7.2, "(7, 7)")



plt.show()
