terraform {
  required_version = ">= 1.9.0"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 6.0"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
  }

  # State lives in the existing shared bucket, in this stack's own folder.
  # The existing prod state ("prod/") is never touched.
  backend "gcs" {
    bucket = "avishkar-market-intelligence-tfstate"
    prefix = "retention-manager/dev"
  }
}

provider "google" {
  project = var.project_id
  region  = var.region
}
