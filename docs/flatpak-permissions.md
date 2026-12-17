# Flatpak permissions

## Access to your home folder

Penfold has access to your home folder to **remember its history** (recent documents, where you left them, etc.)
after you restart your computer.

If you would rather remove this permission, run in the terminal:

```
flatpak override --user --nofilesystem=home io.github.ibanurq.Penfold
```

If you prefer a graphical tool, [Flatseal](https://flathub.org/apps/com.github.tchx84.Flatseal) for example, turn off
this option:

<p align="center">
  <img src="images/flatseal_home.png" alt="The option in Flatseal to remove access to the home folder">
</p>

The change takes effect the next time you open Penfold. It will keep working the same, but it will not remember
documents: the history will be grayed out in Preferences and there will be no recent documents.

<p align="center">
  <img src="images/penfold_no_home_access.png" alt="Penfold without access to the home folder">
</p>

## Access to the network

Penfold has access to the network to be able to **download the languages that are not included and the files for the
high accuracy of text recognition**. They are downloaded from the
[Tesseract OCR repositories on GitHub](https://github.com/tesseract-ocr).

Penfold never connects to the internet on its own, only when you ask it to.

If you would rather remove this permission, run in the terminal:

```
flatpak override --user --unshare=network io.github.ibanurq.Penfold
```

If you prefer a graphical tool, [Flatseal](https://flathub.org/apps/com.github.tchx84.Flatseal) for example, turn off
this option:

<p align="center">
  <img src="images/flatseal_network.png" alt="The option in Flatseal to remove access to the network">
</p>

The change takes effect the next time you open Penfold. It will keep working the same, but you will not be able to
download new languages or the high accuracy files. The buttons to do so will be grayed out, and you will only be able
to use the languages you have downloaded and the built-in ones (English and Spanish).

<p align="center">
  <img src="images/penfold_no_network_access.png" alt="Penfold without access to the network">
</p>

## Restore the permissions

To go back to the flatpak's original permissions, click the "Reset" button in Flatseal or run in the terminal:

```
flatpak override --user --reset io.github.ibanurq.Penfold
```
