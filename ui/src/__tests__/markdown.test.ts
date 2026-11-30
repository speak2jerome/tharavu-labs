import { describe, expect, it } from "vitest";
import { embeddedImages, workspacePath } from "../components/Markdown";

describe("pictures in an answer", () => {
  it("accepts paths inside the workspace, however the analyst writes them", () => {
    expect(workspacePath("outputs/fee_by_region.png")).toBe("outputs/fee_by_region.png");
    expect(workspacePath("./outputs/a.png")).toBe("outputs/a.png");
    expect(workspacePath("/workspace/outputs/pbi/page 1.png")).toBe("outputs/pbi/page 1.png");
    expect(workspacePath("outputs/my%20chart.png")).toBe("outputs/my chart.png");
  });

  it("never loads a picture from anywhere else", () => {
    // a URL in model output could carry data out in its query string (text read from the web can ask for that)
    expect(workspacePath("https://example.com/p.png?d=secret")).toBeNull();
    expect(workspacePath("//example.com/p.png")).toBeNull();
    expect(workspacePath("data:image/png;base64,AAAA")).toBeNull();
    expect(workspacePath("file:///C:/Users/x/secret.png")).toBeNull();
    expect(workspacePath("../state/vault/master.key")).toBeNull();
    expect(workspacePath("outputs/../../state/x.png")).toBeNull();
    expect(workspacePath("")).toBeNull();
    expect(workspacePath(undefined)).toBeNull();
  });

  it("finds the charts an answer embeds, so they are not shown twice", () => {
    const md = "West leads.\n\n![Fee income by region](outputs/fee.png)\n\nText ![x](https://e.com/a.png) and ![trend](/workspace/outputs/trend.png \"Monthly\").";
    expect(embeddedImages(md)).toEqual(["outputs/fee.png", "outputs/trend.png"]);
    expect(embeddedImages("no pictures, only a [link](outputs/fee.png)")).toEqual([]);
  });
});
