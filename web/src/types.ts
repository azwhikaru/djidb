export type LanguageCode = "zh_cn" | "en" | "ja";

export interface CatalogTotals {
  products: number;
  series: number;
  releases: number;
  historicalModules: number;
}

export interface CatalogProduct {
  id: string;
  name: string;
  series: string;
  aliases: string[];
  releaseCount: number;
  historicalModuleCount: number;
  latestVersion: string;
  latestDate: string;
  latestArb?: string;
  hasImage?: boolean;
}

export interface CatalogData {
  totals: CatalogTotals;
  series: string[];
  products: CatalogProduct[];
}

export interface FirmwareModule {
  id: string;
  name: string;
  version: string;
  size: number;
  filename: string;
  group: string;
  downloadUrl: string;
  encrypted?: boolean;
  encKey?: string;
}

export interface FirmwareRelease {
  version: string;
  releasedTime: string;
  totalSize: number;
  antirollback: string;
  cfgFilename: string;
  cfgDownloadUrl: string;
  notes: Partial<Record<LanguageCode, string>>;
  modules: FirmwareModule[];
}

export interface HistoricalModule {
  moduleId: string;
  moduleName: string;
  version: string;
  buildDate: string;
  arTag: string;
  filename: string;
  downloadUrl: string;
  encrypted?: boolean;
  encKey?: string;
}

export interface ProductDetail {
  id: string;
  name: string;
  series: string;
  aliases: string[];
  hasImage?: boolean;
  releases: FirmwareRelease[];
  historicalModules: HistoricalModule[];
}

export interface GlobalReleaseItem {
  productId: string;
  productName: string;
  series: string;
  version: string;
  releasedTime: string;
  moduleCount: number;
  totalSize: number;
  antirollback: string;
}

export interface GlobalReleasesData {
  items: GlobalReleaseItem[];
}

/** [productId, productName, series, moduleId, moduleName, version, buildDate, arTag, filename, sig, enc?] */
export type GlobalModuleTuple = [
  string,
  string,
  string,
  string,
  string,
  string,
  string,
  string,
  string,
  string,
  string?,
];

export interface GlobalModulesData {
  items: GlobalModuleTuple[];
}

export interface RuntimeConfig {
  resolverUrl?: string;
}
