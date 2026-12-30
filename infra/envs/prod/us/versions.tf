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

  # "retention-manager/prod" is ours. The bucket's "prod/" folder belongs to another application: never touch it.
  backend "gcs" {
    bucket = "avishkar-market-intelligence-tfstate"
    prefix = "retention-manager/prod"
  }
}

provider "google" {
  project = var.project_id
  region  = var.region
}
