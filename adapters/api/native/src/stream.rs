use std::{convert::Infallible, sync::Arc, time::Duration};

use axum::http::header;
use axum::response::{
    IntoResponse, Response, Sse,
    sse::{Event, KeepAlive},
};
use zeekagent_storage::{Call, Result, events::Subscription};

use super::App;

pub async fn start(app: Arc<App>, call: Call, override_cursor: Option<String>) -> Result<Response> {
    let scope = Subscription::new(
        call.query.get("session_id").cloned(),
        call.query.get("run_id").cloned(),
        call.query
            .get("exclude_deltas")
            .is_some_and(|v| v == "true"),
    )?;
    let cursor = override_cursor
        .filter(|token| !token.is_empty())
        .or_else(|| call.query.get("after").cloned());
    let mut signals = app.store.subscribe();
    let mut stop = app.stop.subscribe();
    let init = scope.clone();
    let mut position = app
        .store
        .read(move |conn| init.start(conn, cursor.as_deref()))
        .await?;
    let frames = async_stream::stream! {
        loop {
            if *stop.borrow() { break; }
            let query=scope.clone();
            let batch=app.store.read(move|conn| query.read(conn,&position)).await;
            let Ok(batch)=batch else {
                // Reconnection validates retention and scope before sending HTTP headers.
                break;
            };
            position=batch.next;
            for frame in batch.frames {
                if *stop.borrow() {return;}
                let event=Event::default().id(frame.token).event(frame.kind).data(frame.data.to_string());
                yield Ok::<_,Infallible>(event);
            }
            if batch.more {continue;}
            tokio::select! {
                _=stop.changed()=>break,
                result=signals.changed()=>if result.is_err(){break;},
                _=tokio::time::sleep(Duration::from_secs(15))=>(),
            }
        }
    };
    let response = Sse::new(frames).keep_alive(
        KeepAlive::new()
            .interval(Duration::from_secs(15))
            .text("keep-alive"),
    );
    Ok((
        [
            (header::CACHE_CONTROL.as_str(), "no-cache, no-transform"),
            ("x-accel-buffering", "no"),
        ],
        response,
    )
        .into_response())
}
