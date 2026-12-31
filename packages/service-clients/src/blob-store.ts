import { BlobServiceClient, RestError } from "@azure/storage-blob";
import { DOCUMENTS_CONTAINER, parseBlobUri } from "./blob-uri.ts";

export class BlobNotFoundError extends Error {
  readonly uri: string;

  constructor(uri: string) {
    super(`Blob not found: ${uri}`);
    this.name = "BlobNotFoundError";
    this.uri = uri;
  }
}

export interface BlobStore {
  put(uri: string, bytes: Uint8Array): Promise<void>;
  get(uri: string): Promise<Uint8Array>;
}

export interface AzureBlobLocation {
  readonly containerName: string;
  readonly blobName: string;
}

export function resolveAzureBlobLocation(
  uri: string,
  containerName = DOCUMENTS_CONTAINER,
): AzureBlobLocation {
  const { tenantId, jobId, ext } = parseBlobUri(uri);
  return {
    containerName,
    blobName: `${tenantId}/${jobId}/document${ext}`,
  };
}

export function createInMemoryBlobStore(): BlobStore {
  const entries = new Map<string, Uint8Array>();

  return {
    async put(uri: string, bytes: Uint8Array): Promise<void> {
      parseBlobUri(uri);
      entries.set(uri, new Uint8Array(bytes));
    },

    async get(uri: string): Promise<Uint8Array> {
      parseBlobUri(uri);
      const stored = entries.get(uri);
      if (stored === undefined) {
        throw new BlobNotFoundError(uri);
      }
      return new Uint8Array(stored);
    },
  };
}

export function createAzureBlobStore(
  connectionString: string,
  containerName = DOCUMENTS_CONTAINER,
): BlobStore {
  const serviceClient = BlobServiceClient.fromConnectionString(connectionString);

  return {
    async put(uri: string, bytes: Uint8Array): Promise<void> {
      const location = resolveAzureBlobLocation(uri, containerName);
      const containerClient = serviceClient.getContainerClient(location.containerName);
      await containerClient.createIfNotExists();
      await containerClient.getBlockBlobClient(location.blobName).uploadData(bytes);
    },

    async get(uri: string): Promise<Uint8Array> {
      const location = resolveAzureBlobLocation(uri, containerName);
      const containerClient = serviceClient.getContainerClient(location.containerName);
      const blobClient = containerClient.getBlockBlobClient(location.blobName);
      try {
        const buffer = await blobClient.downloadToBuffer();
        return new Uint8Array(buffer.buffer, buffer.byteOffset, buffer.byteLength);
      } catch (error) {
        if (error instanceof RestError && error.statusCode === 404) {
          throw new BlobNotFoundError(uri);
        }
        throw error;
      }
    },
  };
}
