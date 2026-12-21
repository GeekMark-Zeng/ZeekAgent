mod common;
use common::document;
use serde_json::{Value, json};
use zeekagent_workflows::{Action, Answer, Error, Graph, Machine, compile, digest};

fn start(doc: Value) -> (Graph, Machine) {
    let graph = compile(&doc).unwrap();
    let machine = graph.start(json!({"topic":"test"})).unwrap();
    (graph, machine)
}

fn apply(g: &Graph, m: &Machine, node: &str, result: Answer) -> Machine {
    let step = g.next(m).unwrap();
    assert_eq!(step.node, node);
    g.advance(m, &step, result).unwrap()
}

fn route(g: &Graph, initial: &Machine, accepted: bool) -> Machine {
    let after = apply(g, initial, "draft", Answer::Output(json!({"text":"draft"})));
    let scored = apply(
        g,
        &after,
        "score",
        Answer::Output(json!({"accepted":accepted})),
    );
    apply(g, &scored, "route", Answer::Automatic)
}

#[test]
fn retained_approval_continues_from_the_existing_producer_without_replaying_it() {
    let (g, initial) = start(document());
    let ready = route(&g, &initial, true);
    assert_eq!(g.next(&ready).unwrap().input, json!({"text":"draft"}));
    let saved = ready.checkpoint().unwrap();
    let restored = g.restore(&saved, &digest(&saved)).unwrap();
    let approved = apply(
        &g,
        &restored,
        "approve",
        Answer::Decision(json!({"approved":true})),
    );
    let formatted = apply(
        &g,
        &approved,
        "format",
        Answer::Output(json!({"text":"formatted"})),
    );
    assert_eq!(
        g.next(&formatted).unwrap().input,
        json!({"text":"formatted"})
    );
    let end = apply(
        &g,
        &formatted,
        "summarize",
        Answer::Output(json!({"text":"summary"})),
    );
    let result = g.next(&end).unwrap();
    assert_eq!(result.action, Action::Completed);
    assert_eq!(result.input, json!({"text":"summary"}));
    assert_eq!(end.state(), &json!({"reports":{"summary":"summary"}}));
    assert_eq!(end.superstep(), 6);
}
#[test]
fn an_old_question_cannot_authorize_a_new_run_step() {
    let (g, initial) = start(document());
    let pending = route(&g, &initial, true);
    let q = g.next(&pending).unwrap();
    let current = g
        .advance(&pending, &q, Answer::Decision(json!({"approved":true})))
        .unwrap();
    assert!(matches!(
        g.advance(&current, &q, Answer::Decision(json!({"approved":true}))),
        Err(Error::Stale)
    ));
}
#[test]
fn a_rejected_approval_can_never_be_replaced_by_a_retry_payload() {
    let mut doc = document();
    doc["nodes"]["approve"]["on_reject"] = json!("pause");
    let (g, initial) = start(doc);
    let pending = route(&g, &initial, true);
    let rejected = apply(
        &g,
        &pending,
        "approve",
        Answer::Decision(json!({"approved":false})),
    );
    let q = g.next(&rejected).unwrap();
    assert_eq!(q.action, Action::Failure);
    assert!(
        g.advance(
            &rejected,
            &q,
            Answer::Decision(json!({
        "action":"replace","output":{"approved":true}}))
        )
        .is_err()
    );
    let retry = apply(
        &g,
        &rejected,
        "approve",
        Answer::Decision(json!({"action":"retry"})),
    );
    assert_eq!(g.next(&retry).unwrap().action, Action::Approval);
}
#[test]
fn a_user_may_authorize_exactly_one_extra_loop_iteration() {
    let (g, mut current) = start(document());
    for _ in 0..3 {
        current = route(&g, &current, false);
    }
    let pause = g.next(&current).unwrap();
    assert_eq!(pause.action, Action::LoopLimit);
    assert_eq!(pause.input["iterations"], 3);
    let allowed = apply(
        &g,
        &current,
        "draft",
        Answer::Decision(json!({"action":"continue_once"})),
    );
    let next = route(&g, &allowed, false);
    assert_eq!(g.next(&next).unwrap().action, Action::LoopLimit);
    assert_eq!(g.next(&next).unwrap().input["iterations"], 4);
}
#[test]
fn corrupted_checkpoint_bytes_cannot_reactivate_a_previously_run_node() {
    let (g, initial) = start(document());
    let mut saved = route(&g, &initial, true).checkpoint().unwrap();
    let expected = digest(&saved);
    saved["ready"] = json!(["draft"]);
    assert!(matches!(g.restore(&saved, &expected), Err(Error::Stale)));
}
#[test]
fn an_unknown_effect_never_uses_the_declared_skip_policy() {
    let (g, initial) = start(document());
    let current = apply(
        &g,
        &initial,
        "draft",
        Answer::Output(json!({"text":"input"})),
    );
    let step = g.next(&current).unwrap();
    assert!(matches!(
        g.advance(&current, &step, Answer::Unknown),
        Err(Error::Unknown)
    ));
    let skipped = apply(&g, &current, "score", Answer::Failed);
    assert_eq!(skipped.nodes()["score"]["status"], "skipped");
}
#[test]
fn state_edits_must_retain_the_declared_schema() {
    let (g, initial) = start(document());
    assert!(
        g.update(&initial, &json!({"reports":{"id":false}}))
            .is_err()
    );
    let updated = g
        .update(&initial, &json!({"reports":{"id":"initial"}}))
        .unwrap();
    assert_eq!(updated.state()["reports"]["id"], "initial");
}
#[test]
fn two_concurrent_distinct_writers_merge_before_the_join() {
    let mut doc = document();
    doc["nodes"]["parallel"] = doc["nodes"]["score"].clone();
    doc["nodes"]["route"]["join"] = json!("all");
    doc["nodes"]["parallel"]["state_writes"] = json!({"reports":{"left":{"value":"left"}}});
    doc["nodes"]["score"]["state_writes"] = json!({"reports":{"right":{"value":"right"}}});
    doc["edges"].as_array_mut().unwrap().extend([
        json!({"from":"draft","to":"parallel"}),
        json!({"from":"parallel","to":"route"}),
    ]);
    let (g, initial) = start(doc);
    let work = apply(
        &g,
        &initial,
        "draft",
        Answer::Output(json!({"text":"input"})),
    );
    let one = apply(
        &g,
        &work,
        "parallel",
        Answer::Output(json!({"accepted":true})),
    );
    assert_eq!(one.ready().collect::<Vec<_>>(), vec!["score"]);
    let two = apply(&g, &one, "score", Answer::Output(json!({"accepted":true})));
    assert_eq!(
        two.state(),
        &json!({"reports":{"left":"left","right":"right"}})
    );
    assert_eq!(g.next(&two).unwrap().node, "route");
}
#[test]
fn a_debug_skip_cannot_rewrite_a_different_pending_node() {
    let (g, initial) = start(document());
    assert!(g.skip(&initial, "score", json!({"accepted":true})).is_err());
    assert!(g.skip(&initial, "draft", json!({"text":12})).is_err());
    let next = g.skip(&initial, "draft", json!({"text":"sample"})).unwrap();
    assert_eq!(g.next(&next).unwrap().input["text"], "sample");
}
