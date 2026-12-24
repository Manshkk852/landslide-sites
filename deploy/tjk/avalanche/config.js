/* Site configuration. Author: Oliver Fletcher-Burgess.
   No map token is needed: the map uses the shaded-relief image in data/ and place names from OpenStreetMap. */
window.APP_CONFIG = {
  site: "avalanche",
  styleOverride: "blank",
  dataBaseUrl: "./data/",
  rasterMode: "image",
  defaultLang: "en",              // used when the browser asks for none of en, ru, tg
  i18n: ["../i18n/", "i18n/"],       // later folders override earlier ones
  serviceWorker: "../sw.js",
  visible: { runout: true, susceptibility: false },   // the paths are the main layer of this map
  llm: { enabled: false }
};
