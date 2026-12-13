/*
 * desktop/preload.js — tells the portal's pages that they are inside the desktop app.
 * Nothing of the computer is exposed: only the app's version and the kind of computer.
 */
'use strict';

const { contextBridge } = require('electron');

const legacy = parseInt(process.versions.electron, 10) < 23;

contextBridge.exposeInMainWorld('desktopApp', {
  platform: process.platform,            // 'win32' | 'darwin' | 'linux'
  legacy: legacy,                        // the Windows 7 / older Mac edition
});

window.addEventListener('DOMContentLoaded', function () {
  document.documentElement.classList.add('in-desktop-app', 'in-desktop-' + process.platform);
});
