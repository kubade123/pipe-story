// Slow CI machines made findBy* / waitFor (1 s) and some tests (5 s) time out now and then: be patient.
import { configure } from "@testing-library/svelte";

configure({ asyncUtilTimeout: 8000 });
