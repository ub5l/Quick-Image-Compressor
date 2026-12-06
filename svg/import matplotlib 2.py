import matplotlib.pyplot as plt
import numpy as np

# Triangle
triangle = plt.Polygon([[1, 2], [3, 6], [5, 2]], fill=False, edgecolor='blue')

# Pentagon
angles = np.linspace(0, 2*np.pi, 6)
pentagon_x = 10 + 2 * np.cos(angles)
pentagon_y = 4 + 2 * np.sin(angles)

# Rectangle
rectangle = plt.Rectangle((14, 2), 4, 3, fill=False, edgecolor='green')


fig, ax = plt.subplots()
ax.add_patch(triangle)
ax.plot(pentagon_x, pentagon_y, color='red')
ax.add_patch(rectangle)


plt.text(3, 1.5, 'Triangle', color='blue')
plt.text(10, 1.5, 'Pentagon', color='red')
plt.text(16, 1.5, 'Rectangle', color='green')

plt.xlim(0, 20)
plt.ylim(0, 8)
plt.grid(True)
plt.title("MY 2D Shapes Grid")
plt.show()