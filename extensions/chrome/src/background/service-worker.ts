import { registerContextMenus } from '../platform/context-menus.js';

chrome.runtime.onInstalled.addListener(() => registerContextMenus());
chrome.runtime.onStartup.addListener(() => registerContextMenus());
