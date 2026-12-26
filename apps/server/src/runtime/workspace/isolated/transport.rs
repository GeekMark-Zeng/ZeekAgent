use super::*;
use containers::{
    Access,
    Error::{Authority, Transport},
    File, Pending, Pipe, Target,
};

pub(super) struct Bridge {
    pub(super) live: Live,
    pub(super) files: native::FrozenInputs,
    pub(super) binding: native::Binding,
    pub(super) targets: Vec<Target>,
}

pub(super) fn authorized(db: &Connection, req: &Call, live: &Live) -> Result<native::Authority> {
    configuration::container_settings_on_disk(db, &live.owner, live.store.directory())?;
    effects::authority(db, req, &live.owner, &live.operation)
}

impl Access for Bridge {
    fn check(&self) -> Pending<'_, ()> {
        Box::pin(async move {
            let live = self.live.clone();
            let req = call(&live.store, "checkContainerAccess");
            let current = self
                .live
                .store
                .read(move |db| authorized(db, &req, &live))
                .await
                .map_err(|_| Authority)?;
            if current.binding != self.binding {
                return Err(Authority);
            }
            Ok(())
        })
    }

    fn read<'a>(&'a self, file: &'a File) -> Pending<'a, Vec<u8>> {
        Box::pin(async move {
            let files = self.files.clone();
            let binding = self.binding.clone();
            let path = file.path.clone();
            tokio::task::spawn_blocking(move || files.container_resource(&binding, &path))
                .await
                .map_err(|_| Transport)?
                .map_err(|_| Authority)
        })
    }

    fn connect<'a>(&'a self, target: &'a Target) -> Pending<'a, Box<dyn Pipe>> {
        Box::pin(async move {
            if !self.targets.contains(target) {
                return Err(Authority);
            }
            self.check().await?;
            let addresses = zeekagent_network::resolve_endpoint(
                &target.host,
                target.port,
                target.allow_private,
            )
            .await
            .map_err(|_| Authority)?;
            for address in addresses {
                self.check().await?;
                if let Ok(socket) = tokio::net::TcpStream::connect(address).await {
                    self.check().await?;
                    return Ok(Box::new(socket) as Box<dyn Pipe>);
                }
            }
            Err(Transport)
        })
    }
}
