import "$shared/errors";
import { mount } from "svelte";
import "../../app/src/app.css";
import "./phone.css";
import Companion from "./Companion.svelte";

export default mount(Companion, { target: document.getElementById("app")! });
