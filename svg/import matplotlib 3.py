import matplotlib.pyplot as plt
from matplotlib.patches import Ellipse


center = (0, 0)

# Circle 
circle = plt.Circle(center, radius=4, fill=False, edgecolor='blue', label='Circle')

# Ellipse
ellipse = Ellipse(center, width=10, height=4, fill=False, edgecolor='red', linestyle='--', label='Ellipse')

# Plotting
fig, ax = plt.subplots()
ax.add_patch(circle)
ax.add_patch(ellipse)

plt.xlim(-7, 7)
plt.ylim(-7, 7)
plt.axhline(0, color='black', linewidth=0.5)
plt.axvline(0, color='black', linewidth=0.5)
plt.grid(True)
plt.legend()
plt.title("Circle & Ellipse ")
plt.show()