import { beforeEach,describe,expect,it,vi } from "vitest";
const transport=vi.hoisted(()=>({request:vi.fn()}));
vi.mock("../src/bridge/channel-client",()=>transport);
import { CoreApi } from "../src/state/api";
import { validateBody,editableValues,getOperation,defaultValue } from "../src/contracts/schema-tools";
import { schemas } from "../src/contracts/schemas";
const response=(data:unknown)=>({status:200,headers:{etag:'"1"'},data});
beforeEach(()=>transport.request.mockReset());
describe("CoreService resource cache",()=>{
  it("holds filters and snapshot identity across frozen list pages",async()=>{
    transport.request.mockResolvedValueOnce(response({items:[{id:"s1"}],next_cursor:"page-2",snapshot_cursor:"snapshot-1"})).mockResolvedValueOnce(response({items:[{id:"s2"}],next_cursor:null,snapshot_cursor:"snapshot-1"}));
    const rows=await new CoreApi().list("listSessions",{query:{workspace_id:"w1",archived:false}});
    expect(rows.map(row=>row.id)).toEqual(["s1","s2"]);
    expect(transport.request.mock.calls[1]).toEqual(["listSessions",{query:{workspace_id:"w1",archived:false,cursor:"page-2",snapshot_cursor:"snapshot-1"}}]);
  });
  it("does not let a late response restore data from the previous connection",async()=>{
    let complete!:(value:unknown)=>void;
    transport.request.mockReturnValue(new Promise(resolve=>{complete=resolve;}));
    const api=new CoreApi();const pending=api.read("listSessions");api.clear();complete(response({items:[{id:"old-service"}]}));await pending;
    expect(api.snapshot(api.key("listSessions"))).toEqual({loading:false,loaded:false});
  });
  it("shares concurrent reads of one resource",async()=>{
    transport.request.mockResolvedValue(response({id:"s1",title:"Current"}));
    const api=new CoreApi();await Promise.all([api.read("getSession",{path:{session_id:"s1"}}),api.read("getSession",{path:{session_id:"s1"}})]);
    expect(transport.request).toHaveBeenCalledTimes(1);
    expect(api.snapshot(api.key("getSession",{path:{session_id:"s1"}})).data).toEqual({id:"s1",title:"Current"});
  });
  it("refuses external snapshot links",async()=>{
    await expect(new CoreApi().follow("https://example.com/api/v1/sessions")).rejects.toThrow("CoreService API");
    expect(transport.request).not.toHaveBeenCalled();
  });
});
describe("Service schema editing",()=>{
  it("retains object properties alongside conditional allOf constraints",()=>{
    expect(defaultValue(schemas.WriteScope)).toEqual({scope:"user"});
  });
  it("rejects incomplete provider models before submission",()=>{
    expect(validateBody("createProvider",{definition:{name:"Local",protocol:"openai_chat",base_url:"http://127.0.0.1:9000",model_profiles:[{name:"custom"}]},write_scope:{kind:"user"}}).length).toBeGreaterThan(0);
  });
  it("preserves independent model definitions while excluding resource metadata",()=>{
    const definition={name:"Local",protocol:"openai_chat",base_url:"http://127.0.0.1:9000",model_profiles:[{name:"first",max_input_tokens:8000,max_output_tokens:1000},{name:"second",max_input_tokens:32000,max_output_tokens:2000}]};
    expect(editableValues(getOperation("patchProvider").body,{id:"p1",version:7,definition,enabled:true})).toEqual({definition,enabled:true});
  });
});
