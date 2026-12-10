import "$shared/errors";
import { mount } from "svelte";
import "../../app/src/app.css";
import "./phone.css";
import { setPhotoLoader } from "$shared/photos";
import { photoData } from "./lib/phone";
import Companion from "./Companion.svelte";

// the phone has no files of its own: pictures come from the PC through the Android plugin
setPhotoLoader(photoData);

export default mount(Companion, { target: document.getElementById("app")! });
