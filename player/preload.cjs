// The only door between a window and the program: named messages, nothing else.
const { contextBridge, ipcRenderer, webUtils } = require('electron');
contextBridge.exposeInMainWorld('gig', {
  send: (name, data) => ipcRenderer.send('gig', name, data),
  ask: (name, data) => ipcRenderer.invoke('gig', name, data),
  pathOf: (file) => webUtils.getPathForFile(file),
  on: (fn) => ipcRenderer.on('gig', (_event, name, data) => fn(name, data)),
});
