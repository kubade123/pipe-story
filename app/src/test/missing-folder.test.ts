import { fireEvent, render, screen, waitFor } from "@testing-library/svelte";
import { beforeEach, describe, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({
  dataFolderState: vi.fn(),
  dataFolderUse: vi.fn(),
  dataFolderUseDefault: vi.fn(),
  pickFolder: vi.fn(),
}));
vi.mock("../lib/api", () => api);

import MissingFolder from "../lib/MissingFolder.svelte";

const info = { missing: true, path: "D:\\PipeStory", default_path: "C:\\Users\\you\\AppData\\Local\\PipeStory" };
beforeEach(() => Object.values(api).forEach((f) => f.mockReset()));

describe("data folder not found screen", () => {
  it("retry: still missing says so; found continues", async () => {
    const onfixed = vi.fn();
    render(MissingFolder, { info, onfixed });
    api.dataFolderState.mockResolvedValueOnce(info);
    await fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect((await screen.findByTestId("missing-error")).textContent).toContain("still not found");
    expect(onfixed).not.toHaveBeenCalled();
    api.dataFolderState.mockResolvedValueOnce({ ...info, missing: false });
    await fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(onfixed).toHaveBeenCalled());
  });

  it("choose folder points the app at it", async () => {
    const onfixed = vi.fn();
    api.pickFolder.mockResolvedValue("E:\\Backup\\PipeStory");
    api.dataFolderUse.mockResolvedValue(undefined);
    render(MissingFolder, { info, onfixed });
    await fireEvent.click(screen.getByRole("button", { name: "Choose folder…" }));
    await waitFor(() => expect(api.dataFolderUse).toHaveBeenCalledWith("E:\\Backup\\PipeStory"));
    expect(onfixed).toHaveBeenCalled();
  });

  it("a cancelled picker changes nothing", async () => {
    api.pickFolder.mockResolvedValue(null);
    render(MissingFolder, { info, onfixed: vi.fn() });
    await fireEvent.click(screen.getByRole("button", { name: "Choose folder…" }));
    await waitFor(() => expect(api.pickFolder).toHaveBeenCalled());
    expect(api.dataFolderUse).not.toHaveBeenCalled();
  });

  it("the default folder needs a confirm first", async () => {
    const onfixed = vi.fn();
    api.dataFolderUseDefault.mockResolvedValue(undefined);
    render(MissingFolder, { info, onfixed });
    await fireEvent.click(screen.getByRole("button", { name: "Use default folder" }));
    expect(api.dataFolderUseDefault).not.toHaveBeenCalled();
    expect(screen.getByTestId("missing-confirm").textContent).toContain("fresh start");
    await fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByTestId("missing-confirm")).toBeNull();
    await fireEvent.click(screen.getByRole("button", { name: "Use default folder" }));
    await fireEvent.click(screen.getByRole("button", { name: "Yes, use the default folder" }));
    await waitFor(() => expect(api.dataFolderUseDefault).toHaveBeenCalled());
    expect(onfixed).toHaveBeenCalled();
  });
});
