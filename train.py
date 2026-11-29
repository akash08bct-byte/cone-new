import cv2
import joblib
import torch
import numpy as np

from pathlib import Path
from PIL import Image
from torchvision import models, transforms
from torch.utils.data import Dataset, DataLoader
from sklearn.neighbors import NearestNeighbors
from tqdm import tqdm
from classes.split_thread import split_thread_tip

# ================= EFFICIENTNET B7 =================

class EffB7_Feature(torch.nn.Module):

    def __init__(self):
        super().__init__()
        model = models.efficientnet_b7(
            weights=models.EfficientNet_B7_Weights.IMAGENET1K_V1
        )
        self.backbone = model.features
        self.pool = torch.nn.AdaptiveAvgPool2d((1, 1))

        self.eval()
        for parameter in self.parameters():
            parameter.requires_grad = False

    @torch.no_grad()
    def forward(self, x):
        x = self.backbone(x)
        x = self.pool(x)
        return torch.flatten(x, 1)  # [B, 2560]


# ================= DATASET =================

class GoodConeDataset(Dataset):

    VALID_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff"}

    def __init__(self, image_dir, img_size):
        self.image_dir = Path(image_dir)

        # sorted -> deterministic embedding order across runs
        self.image_paths = sorted(
            p for p in self.image_dir.rglob("*")
            if p.is_file() and p.suffix.lower() in self.VALID_EXTENSIONS
        )

        if not self.image_paths:
            raise RuntimeError(f"No images found in {self.image_dir}")

        self.transform = transforms.Compose([
            transforms.Resize((img_size, img_size)),
            transforms.ToTensor(),
            transforms.Normalize(
                mean=[0.485, 0.456, 0.406],
                std=[0.229, 0.224, 0.225]
            )
        ])

    def __len__(self):
        return len(self.image_paths)

    def __getitem__(self, index):
        image_path = self.image_paths[index]

        image = Image.open(image_path).convert("RGB")
        image_bgr = cv2.cvtColor(np.array(image), cv2.COLOR_RGB2BGR)

        # Separate thread body and tip
        thread, tip = split_thread_tip(image_bgr)

        if thread is None or thread.size == 0:
            raise RuntimeError(f"split_thread_tip failed for: {image_path}")

        thread_rgb = cv2.cvtColor(thread, cv2.COLOR_BGR2RGB)
        return self.transform(Image.fromarray(thread_rgb))


# ================= TRAINING =================

def train_knn(GOOD_IMAGE_DIR, OUTPUT_PATH, USE_CPU=False, IMG_SIZE=224,
              BATCH_SIZE=8, K_NEIGHBORS=5):

    OUTPUT_PATH = Path(OUTPUT_PATH)

    USE_CUDA = (not USE_CPU) and torch.cuda.is_available()
    DEVICE = torch.device("cuda" if USE_CUDA else "cpu")

    print("Loading GOOD cone dataset...")
    dataset = GoodConeDataset(GOOD_IMAGE_DIR, IMG_SIZE)
    print("Total GOOD images:", len(dataset))

    loader = DataLoader(
        dataset,
        batch_size=BATCH_SIZE,
        shuffle=False,
        num_workers=0,
        pin_memory=USE_CUDA
    )

    print("Loading EfficientNet-B7...")
    model = EffB7_Feature().to(DEVICE)
    if USE_CUDA:
        model = model.to(memory_format=torch.channels_last)
    model.eval()

    all_embeddings = []

    print("Extracting features...")
    with torch.inference_mode():
        for images in tqdm(loader):
            images = images.to(DEVICE, non_blocking=USE_CUDA)
            if USE_CUDA:
                images = images.to(memory_format=torch.channels_last)

            emb = model(images).float().cpu().numpy()
            all_embeddings.append(emb)

    embeddings = np.concatenate(all_embeddings, axis=0)
    print("Embedding shape:", embeddings.shape)

    # ================= NORMALIZATION =================
    embed_mean = embeddings.mean(axis=0)
    embed_std = embeddings.std(axis=0)
    embed_std[embed_std < 1e-8] = 1.0  # prevent division by zero

    embeddings_z = (embeddings - embed_mean) / embed_std

    # ================= KNN =================
    n_neighbors = min(K_NEIGHBORS, len(embeddings_z))

    print("Training kNN...")
    print("Neighbors:", n_neighbors)

    knn = NearestNeighbors(
        n_neighbors=n_neighbors,
        algorithm="auto",
        metric="euclidean",
        n_jobs=-1
    )
    knn.fit(embeddings_z)

    # ================= SAVE ARTIFACT =================
    artifact = {
        "model_name": "efficientnet_b7_imagenet1k_v1",
        "img_size": IMG_SIZE,
        "knn": knn,
        "embed_mean": embed_mean.astype(np.float32),
        "embed_std": embed_std.astype(np.float32),
        "n_neighbors": n_neighbors,
        "feature_dim": embeddings.shape[1],
    }

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(artifact, OUTPUT_PATH, compress=3)

    print("\nTraining completed!")
    print("Artifact saved:", OUTPUT_PATH)
    print("Total training images:", len(embeddings))
    print("Feature dimension:", embeddings.shape[1])


if __name__ == "__main__":
    GOOD_IMAGE_DIR = Path("ConeI_Data/training_images/gg_hh_jj/top_white")
    OUTPUT_PATH = Path("ConeI_Data/models/b7_knn_artifact.joblib")

    train_knn(GOOD_IMAGE_DIR, OUTPUT_PATH)
