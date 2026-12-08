import { $ } from "./common.js";
import { startPhone } from "./phone.js";

startPhone(
  { screen: $("#phone"), dot: $("#ph-dot"), text: $("#ph-text"), speak: $("#preview-speak") },
  { name: "Emulador (ventana)" },
);
