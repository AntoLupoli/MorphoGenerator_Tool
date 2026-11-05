# MorphoGenerator Tool (v1.0)

**MorphoGenerator Tool** is an scientific desktop application for the **real-time CFD visualization**, parametric analysis, morphological design, and 3D exploration of **MorphoGenerator**  device.

---

## Key Features

### 1. 3D Model Explorer (Morphogenerator)
- Interactive **3D Viewer** for inspecting internal geometry and flow channels.
- Real-time **clipping planes** (X, Y, Z axes) with adjustable offset, rotation, and lighting.
- Quick preset views (Top, Isometric, Front, Side).

![img_1.png](img_1.png)

### 2. Morphogenerator Parameters
- **Simulate Mode**:
  - Real-time calculation of internal, external, and total **DSI** (Degree of Swirling Interaction) and petal geometry metrics.
  - Supports flow ratios Q in [0.01, 0.99] across nozzle counts N in {2, 3, 4, 5, 6}.
  - Dynamic side inlet configuration: select number of peripheral inlets (0 to 10), angular width (theta), angular rotation (0° - 360°), and spacing distribution.
  - **Multi-Inlet Modes**:
    - **Angular**: Configure peripheral fluid streams from 1 to 10 inlets with adjustable angular width ($\theta$), rotation angle ($0^\circ - 360^\circ$), auto-rotation animation, and equispaced distribution.
    - **Radial**: Configure concentric layered streams (1 to 10 concentric rings).
    
  ![img.png](img.png)
   
- **Optimize Mode**:
  - Specify target DSI or perimeter metrics to analytically solve for matching (Q, N) pairs.
  - Instant side-by-side preview of predicted streamline topologies.

  ![img_2.png](img_2.png)


### 3. Correlation Plots
- Choose different variables to plot.
- Interactive series selection, customizable styling, and direct image/vector export.

![img_3.png](img_3.png)

---

## Installation & Setup

### Prerequisites
- Python **3.10+**
### 1. Clone or Download
```bash
cd Morpho_tool
```

### 2. Install Dependencies
```bash
pip install -r requirements.txt
```

### 3. Launch Application
```bash
python main.py
```

---

## Building the Standalone Executable (.exe)

To generate a standalone, single-file Windows executable with embedded assets and custom icon (or download it directly from Releases):

1. Run the build script:
   ```cmd
   build.bat
   ```
2. The compiled application will be generated in:
   ```
   dist\MorphoGenerator_Tool.exe
   ```

---

## Project Architecture

```
Morpho_tool/
|-- app/
|   |-- core/                  # Analytical solvers & data models
|   |   |-- correlations.py    # Polynomial correlation coefficients
|   |   |-- solver.py          # Forward/Inverse/Sweep engines
|   |   |-- statistics.py      # Statistical evaluation metrics
|   |   |-- image_loader.py    # Streamline simulation image loader
|   |   |-- flow_sync.py       # Data synchronization & caching
|   |   |-- sector_renderer.py # 2D sector dual-plane rendering engine
|   |   +-- coaxial_renderer.py# Coaxial layer dual-plane rendering engine
|   |-- views/                 # UI View modules (CustomTkinter)
|   |   |-- glb_viewer.py      # 3D GLB model interactive viewer
|   |   |-- parameters.py      # Forward & Inverse parameter solver view
|   |   |-- plot_correlation.py# Polynomial correlation plotter
|   |   |-- settings.py        # Application settings & scaling
|   |   +-- guide.py           # In-app manual and documentation
|   |-- app.py                 # Main window, sidebar navigation & layout
|   |-- theme.py               # Color palettes, typography & dynamic icons
|   +-- i18n.py                # Multi-language localization dictionary
|-- main.py                    # Application launch entry point
|-- build.bat                  # PyInstaller one-click build script
|-- app.ico                    # Multi-resolution application icon
+-- requirements.txt           # Python package dependencies
```

---

## Scientific Publication & Citation

If you use **MorphoGenerator Tool** or its morphological correlation models in your research, please cite the reference paper:

> **Morphogeneration: Continuous chaotic flow of flower-shape microstructures**  
> *Chemical Engineering Journal*  
> 🔗 **Paper Link**: [ScienceDirect Article](https://www.sciencedirect.com/science/article/pii/S1385894726047418)

---

## License & Attribution
Developed for the **MorphoGenerator Project** - Universita degli Studi di Napoli Federico II.
