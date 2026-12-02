# GTA V - YTD Texture Studio

### Advanced YTD Texture Dictionary Viewer & Editor
### V11 Performance Edition

GTA V YTD Texture Studio is a desktop application developed to manage and edit GTA V YTD texture dictionaries.

The application provides tools for browsing YTD files, previewing textures, exporting texture images, replacing existing textures, adding new textures, renaming entries, and managing texture properties.

A dedicated modified-files workflow is used to protect original YTD files during editing.

## About This Project

This is an independently developed personal software project.

I developed this application out of my own interest in software engineering, Python desktop applications, game asset management, and GTA V modding tools.

It was not developed as a university assignment or academic research project.

## Current Features

### YTD File Management
- Load multiple GTA V YTD files.
- Browse loaded texture dictionaries.
- Display textures inside selected YTD files.
- Rename YTD entries.
- Switch between View Mode and Edit Mode.
- Organize modified YTD files separately.

### Texture Preview & Browsing
- YTD texture gallery.
- Texture card view.
- Individual texture viewer.
- Texture previews.
- Display texture names and dimensions.
- Display texture format information.
- Display mipmap information.
- Preview caching and optimized rendering.

### Texture Exporting
- Export selected textures.
- Export textures as PNG.
- Export textures as DDS.
- Choose an export folder.
- Configurable export format.
- Optional random export naming.
- Export operation logs.

### Texture Replacement
- Replace existing textures.
- Import replacement images from:
  - PNG
  - DDS
  - BMP
- Configure replacement texture options.
- Adjust pixel format.
- Adjust texture resolution.
- Configure mipmap levels.
- Lock or unlock aspect ratio.
- Validate converted texture output.
- Rebuild modified YTD dictionaries.

### Adding & Managing Textures
- Add new textures to YTD dictionaries.
- Add multiple textures.
- Rename individual textures.
- Delete selected textures.
- Rename YTD files.
- Handle duplicate texture names.
- Maintain texture references during modifications.

### Supported Texture Formats

The application integrates with TexFury for YTD dictionary extraction and rebuilding.

Available texture format options include:

- BC1 (DXT1)
- BC3 (DXT5)
- BC4 (ATI1)
- BC5 (ATI2)
- BC7
- R8G8B8A8
- A8R8G8B8

Actual format availability depends on the texture and the capabilities of the underlying library.

### Original File Protection
- Original YTD files are not directly modified through the application's editing workflow.
- Uses a separate modified_files directory.
- Supports preparing working copies of loaded YTD files.
- Creates modified versions separately.
- Maintains operation logs.
- Maintains replacement logs.
- Maintains export logs.
- Maintains application logs.

### User Interface & Performance
- Modern dark-themed interface.
- View Mode and Edit Mode.
- Drag-and-drop support when TkinterDnD2 is installed.
- Background file processing.
- Progress indicators.
- Texture preview caching.
- Optimized gallery rendering.
- Configurable export settings.
- Operations logging.

## Technologies Used
- Python
- Tkinter
- Tkinter ttk
- Pillow (PIL)
- TexFury
- TkinterDnD2 (Optional)
- Python Threading
- Python Queue
- ConfigParser
- Python Standard Libraries

### Texture Processing Engine

TexFury is used for:

- Extracting GTA V YTD texture dictionaries.
- Managing texture data.
- Creating texture dictionaries from modified files.
- Rebuilding YTD files.

Pillow is used for image loading, previewing, and image-related processing.

## Installation

Install Pillow:

    pip install pillow

Optional drag-and-drop support:

    pip install tkinterdnd2

The application also requires the TexFury library that provides the following Python imports:

    from texfury import (
        extract_dict,
        Texture,
        BCFormat,
        create_dict_from_folder,
        Game
    )

Install and configure TexFury according to the distribution of the library you use. Make sure the texfury module is accessible from the same Python environment.

## Running the Application

    python GTA_V_YTD_Texture_Studio_V11.py

## Future Enhancements

GTA V YTD Texture Studio is under continuous development.

Future versions may introduce additional functionality, new texture processing capabilities, and improvements to performance and usability.

Potential enhancements include:

- Expanded texture format compatibility.
- Improved BC texture format handling.
- Advanced mipmap editing and generation controls.
- Batch texture replacement and processing.
- Advanced texture comparison tools.
- More detailed texture metadata inspection.
- Improved YTD validation and integrity checking.
- Additional image import and export formats.
- More advanced texture conversion options.
- Improved handling of large YTD dictionaries.
- Extended texture organization features.
- Enhanced backup and recovery options.
- Additional performance optimizations.
- More customization options for the user interface.

Additional texture processing technologies and libraries may be integrated into future versions.

These are future development plans and are not all implemented in the current V11 release.

## Disclaimer

This is an independent community-developed utility. It is not affiliated with, endorsed by, or officially connected to Rockstar Games or Take-Two Interactive.

Always maintain independent backups of original game files before performing modifications.
