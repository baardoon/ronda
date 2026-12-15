import '@fontsource-variable/inter';
import '@fontsource-variable/jetbrains-mono';
import { mount } from 'svelte';
import './app.css';
import './touch.css';
import App from './App.svelte';
import { setTheme, theme } from './lib/app.svelte.js';

setTheme(theme());
mount(App, { target: document.body });
