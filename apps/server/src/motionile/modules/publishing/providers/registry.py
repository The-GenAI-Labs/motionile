from collections.abc import Callable

from motionile.modules.publishing.domain import Platform
from motionile.modules.publishing.providers.base import (
    ProviderConfig,
    ProviderDescriptor,
    ProviderHttp,
    PublisherProvider,
)

type ProviderFactory = Callable[[ProviderConfig, ProviderHttp], PublisherProvider]


class ProviderNotRegisteredError(LookupError):
    def __init__(self, platform: Platform) -> None:
        super().__init__(f"no publisher provider is registered for {platform.value}")
        self.platform = platform


class ProviderAlreadyRegisteredError(ValueError):
    def __init__(self, platform: Platform) -> None:
        super().__init__(f"a publisher provider is already registered for {platform.value}")
        self.platform = platform


class ProviderRegistry:
    def __init__(self) -> None:
        self._factories: dict[Platform, ProviderFactory] = {}
        self._descriptors: dict[Platform, ProviderDescriptor] = {}

    def register[ProviderT: PublisherProvider](self, provider_class: type[ProviderT]) -> type[ProviderT]:
        self.add(provider_class.descriptor, provider_class)
        return provider_class

    def add(self, descriptor: ProviderDescriptor, factory: ProviderFactory) -> None:
        if descriptor.platform in self._factories:
            raise ProviderAlreadyRegisteredError(descriptor.platform)
        self._factories[descriptor.platform] = factory
        self._descriptors[descriptor.platform] = descriptor

    def replace(self, descriptor: ProviderDescriptor, factory: ProviderFactory) -> None:
        self._factories[descriptor.platform] = factory
        self._descriptors[descriptor.platform] = descriptor

    def has(self, platform: Platform) -> bool:
        return platform in self._factories

    def platforms(self) -> frozenset[Platform]:
        return frozenset(self._factories)

    def descriptor(self, platform: Platform) -> ProviderDescriptor:
        descriptor = self._descriptors.get(platform)
        if descriptor is None:
            raise ProviderNotRegisteredError(platform)
        return descriptor

    def build(self, config: ProviderConfig, http: ProviderHttp) -> PublisherProvider:
        factory = self._factories.get(config.platform)
        if factory is None:
            raise ProviderNotRegisteredError(config.platform)
        return factory(config, http)


provider_registry = ProviderRegistry()
